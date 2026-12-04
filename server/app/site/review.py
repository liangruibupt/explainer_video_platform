"""Global review across the section sub-agents of a 3D website (docs/SITE_CONTRACT.md §7).

global_review(sd, sources, groups) builds one page with every section's current source, takes
stills of every section at p = 0.5 and 0.95 plus the frames around each boundary between
sections owned by different sub-agents (p = 0.98 of the earlier section, p = 0.04 of the next),
checks renderer.info against the performance budget (§8: ≤ 400k triangles, ≤ 300 draw calls
per frame), puts the stills on contact sheets and asks one vision call for what a single
sub-agent cannot see: style drift between groups, jumps at group boundaries, and the 3D
problems camera_clip, model_offscreen, hotspot_misplaced, text_over_model.
Writes review/sheet.jpg (+ review/sheet_<k>.jpg when the stills need several images) and
review/global.json.

Owner names, grid size and contact sheets are reused from app.canvas.review / app.canvas.page.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import TYPE_CHECKING

from ..canvas import review as CR
from ..canvas.page import contact_sheet
from . import design as D
from . import workers as W

if TYPE_CHECKING:
    from .workers import SiteContext

SITE_KINDS = ("camera_clip", "model_offscreen", "hotspot_misplaced", "text_over_model", "perf")
KINDS = tuple(k for k in CR.KINDS if k != "caption_zone") + SITE_KINDS
ALIASES = {**{k: v for k, v in CR.ALIASES.items() if v in KINDS},
           "camera": "camera_clip", "clipping_camera": "camera_clip", "inside_model": "camera_clip",
           "near_clip": "camera_clip", "offscreen_model": "model_offscreen",
           "model_off_screen": "model_offscreen", "out_of_frame": "model_offscreen",
           "hotspot": "hotspot_misplaced", "label_misplaced": "hotspot_misplaced",
           "text_over": "text_over_model", "text_on_model": "text_over_model",
           "performance": "perf", "budget": "perf"}
PER_IMAGE, COLS, CELL_W = CR.PER_IMAGE, CR.COLS, CR.CELL_W
P_MID, P_END, P_BOUND_OUT, P_BOUND_IN = 0.5, 0.95, 0.98, 0.04

SYSTEM = """You are the art director doing the final consistency review of a cinematic,
scroll-driven 3D website (three.js). Each section is one camera move plus copy in a text column;
several sub-agents wrote the sections, each a group of 1-2 adjacent sections, seeing only their
own, so you are the only reviewer who sees the whole site at once.
You get contact sheets of stills (each cell has a small white label <section_id>@<p> in its
top-left corner; the label strip is not part of the page), the plan, the group plan, the
models' bounding boxes and the theme. Look for:
- style_drift: a section or group whose palette, lighting mood, type, hotspot style or density
  differs from the theme and from the other groups.
- boundary_jump: at a boundary between two owners the end of the earlier section and the start
  of the next must read as one continuous site (camera path continues or cuts on purpose,
  same look); a visual break, leftover objects of the earlier section or a sudden change of
  look is a jump.
- camera_clip: the camera inside or grazing a model (polygons fill the frame, back faces, a
  model cut open by the near plane).
- model_offscreen: the section's subject is out of frame or mostly cut by the frame edge.
- hotspot_misplaced: a hotspot label points at empty space or the wrong part, is off screen,
  or sits on the text column.
- text_over_model: the text column overlaps the subject so either is hard to read.
- overlap / clipped / unreadable: text over text, text cut off, poor contrast or tiny text.
- empty: a frame with nothing meaningful at p=0.5 or p=0.95 (a section whose script failed
  shows the runtime's plain title fallback).
- wrong_content: the picture does not show what the plan says.
severity "error" = a visitor would clearly notice; "warn" = minor polish.
Report each problem once, on the section that must change. Do not report problems you cannot
see. Be specific in "detail" (what, where) and in "fix" (what the section code should change),
in Chinese.
Return ONLY one JSON object, no prose, no code fence:
{"issues": [{"section": "<section id>", "severity": "error|warn",
  "kind": "style_drift|boundary_jump|camera_clip|model_offscreen|hotspot_misplaced|text_over_model|overlap|clipped|unreadable|empty|wrong_content",
  "detail": "...", "fix": "..."}],
 "summary": "一两句中文总评"}
An empty "issues" list is a valid answer."""

RETRY = CR.RETRY


def owners(ids: list[str], groups: list[list[str]]) -> dict:
    """{section id: 'g<k>' (1-based group) or 'sample'} (canvas.review.owners on indexes)."""
    pos = {s: i for i, s in enumerate(ids)}
    own = CR.owners(len(ids), [[pos[s] for s in g if s in pos] for g in groups])
    return dict(zip(ids, own))


def plan_shots(ids: list[str], groups: list[list[str]]) -> list[dict]:
    """Stills in scroll order: [{label, section, p, boundary}] (boundary = 'g1→g2' on the two
    stills that straddle an owner change, else '')."""
    own = owners(ids, groups)
    out = []
    for i, sid in enumerate(ids):
        if i > 0 and own[ids[i - 1]] != own[sid]:
            out.append({"label": f"{sid}@{P_BOUND_IN:.2f}", "section": sid, "p": P_BOUND_IN,
                        "boundary": f"{own[ids[i - 1]]}→{own[sid]}"})
        out.append({"label": f"{sid}@{P_MID:.2f}", "section": sid, "p": P_MID, "boundary": ""})
        nxt = own[ids[i + 1]] if i + 1 < len(ids) else None
        if nxt is not None and nxt != own[sid]:
            out.append({"label": f"{sid}@{P_BOUND_OUT:.2f}", "section": sid, "p": P_BOUND_OUT,
                        "boundary": f"{own[sid]}→{nxt}"})
        else:
            out.append({"label": f"{sid}@{P_END:.2f}", "section": sid, "p": P_END, "boundary": ""})
    return out


def _theme_brief(theme: dict) -> str:
    keep = {k: theme[k] for k in ("palette", "type", "mood_default", "post", "layout",
                                  "hotspot_style", "notes") if k in theme}
    if theme.get("moods"):
        keep["moods"] = list(theme["moods"])
    return json.dumps(keep, ensure_ascii=False, indent=1) if keep else "(no theme)"


def build_prompt(sd: "SiteContext", groups: list[list[str]], shots: list[dict], n_images: int,
                 failed: list[str]) -> str:
    ids = sd.ids
    own = owners(ids, groups)
    lines = [f"Site {sd.width}x{sd.height} stills, {len(ids)} sections, text column on the "
             f"{(sd.theme or {}).get('layout', 'left')} side.", "",
             "## Theme (theme.json)", _theme_brief(sd.theme or {}), "",
             "## Models", W.assets_text(sd.assets), "",
             "## Plan (scroll order; owner = the sub-agent group that wrote it)"]
    for s in sd.scenes:
        hs = "; ".join(f"{h.get('label')}→{h.get('part')}" for h in s.get("hotspots") or [])
        lines.append(f"- {s['id']} [{own[s['id']]}] {s.get('kind', '')} {s.get('heading', '')}\n"
                     f"  body: {s.get('body', '')}\n  assets: {s.get('assets') or []}, "
                     f"mood: {s.get('mood') or '-'}" + (f"\n  hotspots: {hs}" if hs else ""))
    lines += ["", "## Groups"]
    for k, g in enumerate(groups, start=1):
        lines.append(f"- g{k}: " + ", ".join(g))
    samp = [s for s in ids if own[s] == "sample"]
    if samp:
        lines.append("- sample (the design sample section, written first; the reference look): "
                     + ", ".join(samp))
    lines += ["", f"## Stills ({len(shots)} cells over {n_images} sheet image(s), {PER_IMAGE} "
              f"per image, {COLS} per row, left to right, top to bottom)"]
    for k, st in enumerate(shots):
        b = f"  ← BOUNDARY {st['boundary']}" if st["boundary"] else ""
        lines.append(f"{k // PER_IMAGE + 1}.{k % PER_IMAGE + 1} {st['label']}{b}")
    pairs = [(a, b) for a, b in zip(shots, shots[1:])
             if a["boundary"] and a["boundary"] == b["boundary"] and a["section"] != b["section"]]
    if pairs:
        lines += ["", "Boundary still pairs (compare each pair for boundary_jump and style_drift):"]
        lines += [f"- {a['label']} | {b['label']}: owner {a['boundary']}" for a, b in pairs]
    if failed:
        lines += ["", "These sections raised script errors and show the title fallback: "
                  + ", ".join(sorted(failed))]
    lines += ["", "Return the JSON object only."]
    return "\n".join(lines)


def parse_review(text: str, ids: list[str]) -> tuple[dict | None, str]:
    """Vision answer -> ({issues, summary}, '') or (None, error). Like canvas.review
    .parse_review (fences / prose stripped, a bare array accepted, 'id@0.50' mapped back to
    the id, unknown sections dropped) with this module's KINDS and ALIASES; issues carry
    'section' (a 'scene' key is accepted too)."""
    t = (text or "").strip()
    t = re.sub(r"^```[a-zA-Z]*\s*\n?", "", t)
    t = re.sub(r"\n?```\s*$", "", t)
    obj, err = None, "no JSON found"
    dec = json.JSONDecoder()
    for m in re.finditer(r"[\[{]", t):
        try:
            obj, _ = dec.raw_decode(t[m.start():])
        except ValueError as e:
            err = str(e)
            continue
        if isinstance(obj, (dict, list)):
            break
    if isinstance(obj, list):
        obj = {"issues": obj, "summary": ""}
    if not isinstance(obj, dict) or not isinstance(obj.get("issues", []), list):
        return None, err if obj is None else "JSON is not an object with an issues list"
    known = set(ids)
    out = []
    for it in obj.get("issues") or []:
        if not isinstance(it, dict):
            continue
        sid = str(it.get("section") or it.get("scene") or "").strip()
        if sid not in known:
            sid = sid.split("@")[0].strip()
        if sid not in known:
            continue
        kind = re.sub(r"[\s-]+", "_", str(it.get("kind") or "").strip().lower())
        kind = kind if kind in KINDS else ALIASES.get(kind, "wrong_content")
        sev = str(it.get("severity") or "").strip().lower()
        sev = sev if sev in ("error", "warn") else (
            "warn" if sev.startswith(("warn", "minor", "info")) else "error")
        out.append({"section": sid, "severity": sev, "kind": kind,
                    "detail": str(it.get("detail") or "")[:600], "fix": str(it.get("fix") or "")[:600]})
    return {"issues": out, "summary": str(obj.get("summary") or "")[:800]}, ""


def _per_shot(infos, n: int) -> tuple[list[dict], list[str]]:
    """Align render_stills infos to the n shots: (per-shot info or {}, page-level errors)."""
    per, loose = [], []
    infos = list(infos or [])
    for k in range(n):
        x = infos[k] if k < len(infos) and isinstance(infos[k], dict) else {}
        per.append(x)
    for x in infos[n:]:
        loose += W.split_infos([x])[1]
    return per, loose


def global_review(sd: "SiteContext", sources: dict, groups: list[list[str]], log=None, *,
                  rounds: int = 1, effort: str | None = None) -> dict:
    """Writes review/sheet.jpg and review/global.json and returns that object:
    {issues, summary, rounds, stills, groups, render_errors, perf, parse_error}.
    Script errors become `empty` error issues of their section; renderer.info over budget
    becomes `perf` error issues. A vision answer that is not JSON is retried once; never
    raises for model / parse failures."""
    from .. import llm
    say = log or (lambda *_: None)
    out = Path(sd.d) / "review"
    out.mkdir(parents=True, exist_ok=True)
    ids = sd.ids
    shots = plan_shots(ids, groups)
    paths, infos = sd.stills(ids, sources, [(s["section"], s["p"]) for s in shots], out / "stills")
    per, loose = _per_shot(infos, len(shots))
    labels = [s["label"] for s in shots][:len(paths)]
    auto, failed, render_errors, perf = [], [], [], {}
    for st, info in zip(shots, per):
        sid = st["section"]
        _, errs = W.split_infos([info]) if info else ([], [])
        for e in errs:
            render_errors.append({"section": sid, "p": st["p"], "error": e})
        if errs and sid not in failed:
            failed.append(sid)
            auto.append({"section": sid, "severity": "error", "kind": "empty",
                         "detail": f"节脚本报错，画面退回标题节：{errs[0]}"[:600],
                         "fix": "修正 setup/update 里抛出的错误"})
        pf = W.perf_of([info]) if info else {"triangles": 0, "calls": 0}
        cur = perf.setdefault(sid, {"triangles": 0, "calls": 0})
        cur["triangles"], cur["calls"] = max(cur["triangles"], pf["triangles"]), max(cur["calls"], pf["calls"])
    for e in loose:
        render_errors.append({"section": None, "p": None, "error": e})
    for sid, pf in perf.items():
        for it in D.perf_issues([pf], f"{sid}: "):
            auto.append({"section": sid, **it})
    sheets = []
    if paths:
        (out / "sheet.jpg").write_bytes(contact_sheet(paths, cols=4, cell_w=CELL_W, labels=labels))
        for k in range(0, len(paths), PER_IMAGE):
            b = contact_sheet(paths[k:k + PER_IMAGE], cols=COLS, cell_w=CELL_W,
                              labels=labels[k:k + PER_IMAGE])
            sheets.append(b)
            if len(paths) > PER_IMAGE:
                (out / f"sheet_{k // PER_IMAGE + 1}.jpg").write_bytes(b)
    prompt = build_prompt(sd, groups, shots, len(sheets), failed)
    parsed, perr = None, ""
    if sheets:
        try:
            eff = llm.effort_kw(effort)
            text = llm.ask_images(SYSTEM, prompt, sheets, max_tokens=4000, long_side=1568, **eff)
            parsed, perr = parse_review(text, ids)
            if parsed is None:
                say(f"统一检查：返回的不是 JSON（{perr}），重试一次")
                text = llm.ask_images(SYSTEM, prompt + "\n\n" + RETRY, sheets, max_tokens=4000,
                                      long_side=1568, **eff)
                parsed, perr = parse_review(text, ids)
        except Exception as e:  # noqa: BLE001 - a failed review must not fail the job
            perr = f"vision call failed: {e}"[:300]
    else:
        perr = "no stills rendered"
    if parsed is None:
        say(f"统一检查：无法解析结果（{perr}）")
        parsed = {"issues": [], "summary": ""}
    have = {(i["section"], i["kind"]) for i in parsed["issues"]}
    issues = parsed["issues"] + [a for a in auto if (a["section"], a["kind"]) not in have]
    res = {"issues": issues, "summary": parsed["summary"], "rounds": rounds, "stills": shots,
           "groups": [list(g) for g in groups], "render_errors": render_errors, "perf": perf,
           "parse_error": perr or None}
    (out / "global.json").write_text(json.dumps(res, ensure_ascii=False, indent=2))
    n_err = sum(1 for i in issues if i["severity"] == "error")
    say(f"统一检查：{len(shots)} 张截图，{n_err} 个错误，{len(issues) - n_err} 个提醒")
    return res


def issues_by_group(review: dict, ids: list[str], groups: list[list[str]],
                    severity: str = "error") -> dict:
    """{group index k (0-based) or 'sample': [issues]} of the given severity, for revise()."""
    own = owners(ids, groups)
    out: dict = {}
    for it in review.get("issues") or []:
        if severity and it.get("severity") != severity:
            continue
        o = own.get(it.get("section") or it.get("scene"))
        if o is None:
            continue
        out.setdefault("sample" if o == "sample" else int(o[1:]) - 1, []).append(it)
    return out


def error_counts(review: dict) -> dict:
    """{section id: number of error issues}."""
    out: dict = {}
    for it in review.get("issues") or []:
        if it.get("severity") == "error":
            sid = it.get("section") or it.get("scene")
            out[sid] = out.get(sid, 0) + 1
    return out
