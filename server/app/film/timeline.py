"""Load and validate the film timeline spec (timeline.json)."""
from __future__ import annotations

import json
import os
from pathlib import Path

SPEC = Path(__file__).parent / "timeline.json"
MODELS = ("Fal-Kling-V3-Pro", "Fal-MiniMax-H3-Max")
KINDS = ("code", "ai")
TRANSITIONS = ("particle_dissolve", "push_through", "match_cut", "data_dissolve", "crossfade")
TOTAL = 90.0
EPS = 1e-6


class TimelineError(ValueError):
    pass


def _temp_roots() -> list:
    roots = ["/tmp", "/var/tmp"]
    if os.environ.get("TMPDIR"):
        roots.append(os.environ["TMPDIR"])
    return [Path(os.path.realpath(r)) for r in roots]


def film_home() -> Path:
    """Film working dir. It holds the AI-video cap ledger, so it must survive between turns:
    a path under /tmp, /var/tmp or $TMPDIR (wiped by PrivateTmp, reboots) is refused."""
    env = os.environ.get("EVP_FILM_HOME")
    if not env:
        return Path.home() / ".cache" / "evp-film"
    real = Path(os.path.realpath(os.path.expanduser(env)))
    for root in _temp_roots():
        if real == root or root in real.parents:
            raise TimelineError(
                f"EVP_FILM_HOME={env} is under a temporary directory ({root}); the AI-video cap "
                "ledger lives there and would be lost. Point EVP_FILM_HOME at a persistent path.")
    return Path(os.path.expanduser(env))


def load(path: Path = SPEC) -> dict:
    tl = json.loads(Path(path).read_text())
    validate(tl)
    return tl


def _check_shot(shot: dict, errs: list) -> None:
    sid = shot.get("id", "?")
    if shot.get("kind") not in KINDS:
        errs.append(f"shot {sid}: unknown kind {shot.get('kind')!r}")
    if shot.get("kind") == "ai":
        if shot.get("model") not in MODELS:
            errs.append(f"shot {sid}: unknown model {shot.get('model')!r}")
        for key in ("keyframe_prompt", "motion_prompt"):
            if not shot.get(key):
                errs.append(f"shot {sid}: missing {key}")
    if shot.get("duration", 0) <= 0:
        errs.append(f"shot {sid}: duration must be positive")


def _check_contiguous(items: list, start: float, what: str, errs: list) -> float:
    """Items must tile [start, ...) with no gap or overlap; returns the end time."""
    t = start
    for it in items:
        if abs(it["start"] - t) > EPS:
            kind = "gap" if it["start"] > t else "overlap"
            errs.append(f"{what} {it['id']}: {kind} (starts {it['start']}, expected {t})")
        t = it["start"] + it["duration"]
    return t


def validate(tl: dict) -> None:
    """Raise TimelineError listing every problem: gaps, overlaps, total != 90 s, unknown model."""
    errs: list = []
    chapters = tl.get("chapters", [])
    end = _check_contiguous(chapters, 0.0, "chapter", errs)
    if abs(end - TOTAL) > EPS:
        errs.append(f"total duration is {end} s, expected {TOTAL} s")
    for ch in chapters:
        if not ch["shots"]:
            errs.append(f"chapter {ch['id']}: no shots")
            continue
        shot_end = _check_contiguous(ch["shots"], ch["start"], "shot", errs)
        if abs(shot_end - (ch["start"] + ch["duration"])) > EPS:
            errs.append(f"chapter {ch['id']}: shots end at {shot_end}, chapter ends at "
                        f"{ch['start'] + ch['duration']}")
        for shot in ch["shots"]:
            _check_shot(shot, errs)
    ids = [c["id"] for c in chapters]
    trs = tl.get("transitions", [])
    if [(t["from"], t["to"]) for t in trs] != list(zip(ids, ids[1:])):
        errs.append("transitions must link each chapter to the next, in order")
    for t in trs:
        if t["type"] not in TRANSITIONS:
            errs.append(f"transition {t['from']}->{t['to']}: unknown type {t['type']!r}")
        if not 0 < t["duration"] < 15:
            errs.append(f"transition {t['from']}->{t['to']}: duration out of range")
    if errs:
        raise TimelineError("; ".join(errs))


def code_chapters(tl: dict) -> list:
    return [c["id"] for c in tl["chapters"] if all(s["kind"] == "code" for s in c["shots"])]


def format_plan(tl: dict) -> str:
    lines = [f"film: {tl['total_duration']} s at {tl['fps']} fps, {len(tl['chapters'])} chapters"]
    trs = {t["from"]: t for t in tl["transitions"]}
    for ch in tl["chapters"]:
        lines.append(f"{ch['id']}  {ch['start']:>5.1f}-{ch['start'] + ch['duration']:>5.1f}  {ch['title']}")
        for s in ch["shots"]:
            extra = f" model={s['model']}" if s["kind"] == "ai" else ""
            lines.append(f"    {s['id']}  {s['start']:>5.1f} +{s['duration']:g}s  {s['kind']}{extra}")
        if ch["id"] in trs:
            t = trs[ch["id"]]
            lines.append(f"    -> {t['type']} ({t['duration']:g}s) into {t['to']}")
    return "\n".join(lines)
