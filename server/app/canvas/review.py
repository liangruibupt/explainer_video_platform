"""Global review across the sub-agent groups (docs/CANVAS_AGENTS_CONTRACT.md §8.2).

global_review(ctx, codes, groups) renders one page of all scenes with the current codes,
takes stills of every scene at p = 0.5 and 0.95 plus the boundary frames between scenes
owned by different groups (last frame of the earlier scene, frame 14 of the next one), puts
them on one contact sheet and asks one vision call for the issues a single sub-agent cannot
see: style drift between groups, jumps at group boundaries, overlap, clipping, text in the
caption zone, empty or unreadable frames. Writes review/sheet.jpg and review/global.json.

Labels on the sheet: `<sid>@0.50`, `<sid>@0.95` (scene progress), `<sid>@end` (the scene's
last frame) and `<sid>@f14` (frame 14 = the end of the first 15 frames).
Scenes outside every group (the design sample) count as their own owner "sample", so the
boundaries next to the sample scene are checked too.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import TYPE_CHECKING

from . import page

if TYPE_CHECKING:  # part D defines WorkContext in canvas/workers.py
    from .workers import WorkContext

KINDS = ("style_drift", "overlap", "clipped", "empty", "unreadable", "boundary_jump",
         "wrong_content", "caption_zone")
ALIASES = {"drift": "style_drift", "style": "style_drift", "inconsistent": "style_drift",
           "overlapping": "overlap", "collision": "overlap", "clip": "clipped",
           "cut_off": "clipped", "cutoff": "clipped", "offscreen": "clipped",
           "off_screen": "clipped", "truncated": "clipped", "blank": "empty",
           "missing": "empty", "fallback": "empty", "readability": "unreadable",
           "contrast": "unreadable", "illegible": "unreadable", "jump": "boundary_jump",
           "boundary": "boundary_jump", "transition": "boundary_jump", "caption": "caption_zone",
           "safe_area": "caption_zone", "subtitle": "caption_zone", "content": "wrong_content"}
PER_IMAGE = 12          # stills per image sent to the vision call (3 x 4 grid)
COLS = 3
CELL_W = 480

SYSTEM = """You are the art director doing the final consistency review of a narrated
explainer video. Its scenes are drawn frame by frame on an HTML canvas by several
sub-agents; each sub-agent wrote a group of 2-3 adjacent scenes and only ever saw its own
scenes, so you are the only reviewer who sees the whole video at once.
You get contact sheets of stills (each cell has a small white label <scene_id>@<when> in its
top-left corner; the label strip is not part of the video), the storyboard, the group plan
and the style contract. Look for:
- style_drift: a scene or group whose colours, type sizes, fonts, panel/arrow style or
  layout density differ from the style contract and from the other groups.
- boundary_jump: at a boundary between two owners, the earlier scene's last frame must have
  faded out to the plain background and the next scene's frame 14 must be entering from a
  plain background (per the transition rule); leftover elements, a hard cut or a sudden
  change of look across the boundary is a jump.
- overlap: text over text, or text over a shape without a backing panel.
- clipped: text or a shape cut off by the frame edge or by its panel.
- caption_zone: anything other than the plain background inside the bottom caption zone
  (the bottom safe.caption_bottom share of the frame is reserved for burned-in subtitles).
- empty: a frame with nothing meaningful at p=0.5 or p=0.95, or a plain title card where a
  diagram was planned (a draw() failure falls back to a centred title card).
- unreadable: text too small, too low contrast, or too dense to read.
- wrong_content: the picture does not show what the storyboard's visual/narration says.
severity "error" = a viewer would clearly notice (clipped/overlapping text, text in the
caption zone, an empty scene, a visible jump, an obvious style break); "warn" = minor polish.
Report each problem once, on the scene that must change. Do not report problems you cannot
see in the stills. Be specific in "detail" (what, where) and in "fix" (what the scene's code
should change), in Chinese.
Return ONLY one JSON object, no prose, no code fence:
{"issues": [{"scene": "<scene id>", "severity": "error|warn",
  "kind": "style_drift|overlap|clipped|empty|unreadable|boundary_jump|wrong_content|caption_zone",
  "detail": "...", "fix": "..."}],
 "summary": "一两句中文总评"}
An empty "issues" list is a valid answer."""

RETRY = """Your previous answer was not valid JSON. Return ONLY the JSON object described in
the system prompt (no prose, no code fence), for the same stills."""


def owners(n_scenes: int, groups: list[list[int]]) -> list[str]:
    """Owner name of every scene index: 'g<k>' (1-based group number) or 'sample'."""
    out = ["sample"] * n_scenes
    for k, g in enumerate(groups, start=1):
        for i in g:
            if 0 <= i < n_scenes:
                out[i] = f"g{k}"
    return out


def plan_stills(scenes: list[dict], frames: list[int], groups: list[list[int]]) -> list[dict]:
    """Stills to render, in video order: [{label, scene, frame (global), f (in scene), boundary}]
    boundary = 'g1→g2' text on the two frames that straddle an owner change, else ''."""
    starts = page.scene_starts(frames)
    own = owners(len(scenes), groups)
    want: dict[int, dict] = {}

    def add(i, f, tag, boundary=""):
        n = frames[i]
        f = min(max(int(f), 0), n - 1)
        g = starts[i] + f
        if g in want:
            if boundary and not want[g]["boundary"]:
                want[g]["boundary"] = boundary
            return
        want[g] = {"label": f"{scenes[i]['id']}@{tag}", "scene": scenes[i]["id"], "frame": g,
                   "f": f, "boundary": boundary}

    for i, s in enumerate(scenes):
        n = frames[i]
        if i > 0 and own[i] != own[i - 1]:
            add(i, 14, "f14", f"{own[i - 1]}→{own[i]}")
        add(i, round(0.5 * (n - 1)), "0.50")
        add(i, round(0.95 * (n - 1)), "0.95")
        if i + 1 < len(scenes) and own[i + 1] != own[i]:
            add(i, n - 1, "end", f"{own[i]}→{own[i + 1]}")
    return [want[g] for g in sorted(want)]


def _style_brief(style: dict) -> str:
    keep = {k: style[k] for k in ("theme", "type", "safe", "transition", "motion", "notes")
            if k in style}
    if style.get("motifs"):
        keep["motifs"] = [{"name": m.get("name"), "desc": m.get("desc")} for m in style["motifs"]]
    return json.dumps(keep, ensure_ascii=False, indent=1) if keep else "(no style.json: the default dark theme)"


def build_prompt(ctx: "WorkContext", groups: list[list[int]], stills: list[dict],
                 n_images: int, render_errors: list[dict]) -> str:
    own = owners(len(ctx.scenes), groups)
    beats = page.beats_by_scene(ctx.beats)
    cb = ((ctx.style or {}).get("safe") or {}).get("caption_bottom", 0.16)
    lines = [f"Video {ctx.width}x{ctx.height}, 30 fps, {len(ctx.scenes)} scenes. "
             f"Caption zone = bottom {round(cb * 100)}% of the frame.", "",
             "## Style contract (design/style.json)", _style_brief(ctx.style or {}), "",
             "## Storyboard (scene order; owner = the sub-agent group that wrote it)"]
    for i, s in enumerate(ctx.scenes):
        bt = "; ".join(f"「{b['word']}」→{b['cue']}" for b in beats.get(s["id"], []))
        lines.append(f"- {s['id']} [{own[i]}, {ctx.frames[i]} frames] {s.get('title', '')}\n"
                     f"  narration: {s.get('narration', '')}\n  visual: {s.get('visual', '')}"
                     + (f"\n  beats: {bt}" if bt else ""))
    lines += ["", "## Groups"]
    for k, g in enumerate(groups, start=1):
        lines.append(f"- g{k}: " + ", ".join(ctx.scenes[i]["id"] for i in g if i < len(ctx.scenes)))
    if "sample" in own:
        lines.append("- sample (the design sample scene, written first; the reference look): "
                     + ", ".join(s["id"] for s, o in zip(ctx.scenes, own) if o == "sample"))
    lines += ["", f"## Stills ({len(stills)} cells over {n_images} sheet image(s), "
              f"{PER_IMAGE} per image, {COLS} per row, left to right, top to bottom)"]
    for k, st in enumerate(stills):
        b = f"  ← BOUNDARY {st['boundary']}" if st["boundary"] else ""
        lines.append(f"{k // PER_IMAGE + 1}.{k % PER_IMAGE + 1} {st['label']} "
                     f"(frame {st['f']} of the scene){b}")
    bpairs = [(a, b) for a, b in zip(stills, stills[1:])
              if a["boundary"] and a["boundary"] == b["boundary"] and a["scene"] != b["scene"]]
    if bpairs:
        lines += ["", "Boundary frame pairs (compare each pair for boundary_jump and style_drift):"]
        lines += [f"- {a['label']} | {b['label']}: owner {a['boundary']}" for a, b in bpairs]
    if render_errors:
        lines += ["", "These scenes raised draw() errors and show the title-card fallback: "
                  + ", ".join(sorted({e['scene'] for e in render_errors}))]
    lines += ["", "Return the JSON object only."]
    return "\n".join(lines)


def parse_review(text: str, scene_ids: list[str], *, kinds: tuple | None = None,
                 aliases: dict | None = None, id_keys: tuple = ("scene",),
                 out_key: str = "scene") -> tuple[dict | None, str]:
    """Robustly parse the vision answer: strips fences/prose, accepts a bare issues array,
    maps label-style scene names ('id@0.50') back to ids, coerces kinds and severities,
    drops issues on unknown scenes. Returns (obj, '') or (None, error).
    kinds / aliases / id_keys / out_key let other reviewers (cinematic-3d-site's copy) reuse it with
    their own issue kinds and unit key; the defaults are the Canvas ones."""
    kinds = KINDS if kinds is None else tuple(kinds)
    aliases = ALIASES if aliases is None else aliases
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
    ids = set(scene_ids)
    out = []
    for it in obj.get("issues") or []:
        if not isinstance(it, dict):
            continue
        sid = str(next((it[k] for k in id_keys if it.get(k)), "") or "").strip()
        if sid not in ids:
            sid = sid.split("@")[0].strip()
        if sid not in ids:
            continue
        kind = re.sub(r"[\s-]+", "_", str(it.get("kind") or "").strip().lower())
        kind = kind if kind in kinds else aliases.get(kind, "wrong_content")
        sev = str(it.get("severity") or "").strip().lower()
        sev = sev if sev in ("error", "warn") else ("warn" if sev.startswith(("warn", "minor", "info")) else "error")
        out.append({out_key: sid, "severity": sev, "kind": kind,
                    "detail": str(it.get("detail") or "")[:600],
                    "fix": str(it.get("fix") or "")[:600]})
    return {"issues": out, "summary": str(obj.get("summary") or "")[:800]}, ""


def global_review(ctx: "WorkContext", codes: dict, groups: list[list[int]], log=None,
                  *, rounds: int = 1, effort: str | None = None) -> dict:
    """Writes review/sheet.jpg (all stills; review/sheet_<k>.jpg are the parts sent when the
    stills need more than one image) and review/global.json, and returns that object:
    {issues, summary, rounds, stills, groups, render_errors, parse_error}.
    draw() errors become `empty` error issues (the frame showed the title-card fallback).
    A vision answer that is not JSON is retried once; if it fails again, issues holds only
    the render-error issues and parse_error says why. Never raises for model/parse failures.
    effort: Bedrock output_config.effort of the vision call (fast mode "low"); None = default."""
    from .. import llm
    say = log or (lambda *_: None)
    d = Path(ctx.d)
    out = d / "review"
    out.mkdir(parents=True, exist_ok=True)
    ids = [s["id"] for s in ctx.scenes]
    stills = plan_stills(ctx.scenes, ctx.frames, groups)
    html_path = ctx.page(ids, codes)
    paths, errors = page.render_stills(html_path, [s["frame"] for s in stills],
                                       out / "stills", ctx.width, ctx.height, prefix="r")
    labels = [s["label"] for s in stills]
    (out / "sheet.jpg").write_bytes(page.contact_sheet(paths, cols=4, cell_w=CELL_W, labels=labels))
    sheets = []
    for k in range(0, len(paths), PER_IMAGE):
        b = page.contact_sheet(paths[k:k + PER_IMAGE], cols=COLS, cell_w=CELL_W,
                               labels=labels[k:k + PER_IMAGE])
        sheets.append(b)
        if len(paths) > PER_IMAGE:
            (out / f"sheet_{k // PER_IMAGE + 1}.jpg").write_bytes(b)

    seen_err = {}
    for e in errors or []:
        seen_err.setdefault(e.get("scene"), e)
    auto = [{"scene": sid, "severity": "error", "kind": "empty",
             "detail": f"draw() 报错，画面退回标题卡：{e.get('error', '')}"[:600],
             "fix": "修正 draw() 里抛出的错误"} for sid, e in seen_err.items() if sid in ids]

    prompt = build_prompt(ctx, groups, stills, len(sheets), errors or [])
    parsed, perr = None, ""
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
    if parsed is None:
        say(f"统一检查：无法解析结果（{perr}）")
        parsed = {"issues": [], "summary": ""}
    have = {(i["scene"], i["kind"]) for i in parsed["issues"]}
    issues = parsed["issues"] + [a for a in auto if (a["scene"], "empty") not in have]
    res = {"issues": issues, "summary": parsed["summary"], "rounds": rounds,
           "stills": stills, "groups": [[ids[i] for i in g if i < len(ids)] for g in groups],
           "render_errors": errors or [], "parse_error": perr or None}
    (out / "global.json").write_text(json.dumps(res, ensure_ascii=False, indent=2))
    n_err = sum(1 for i in issues if i["severity"] == "error")
    say(f"统一检查：{len(stills)} 张截图，{n_err} 个错误，{len(issues) - n_err} 个提醒")
    return res


def issues_by_group(review: dict, scenes: list[dict], groups: list[list[int]],
                    severity: str = "error") -> dict:
    """{group index k (0-based) or 'sample': [issues]} of the given severity, for revise()."""
    own = {s["id"]: o for s, o in zip(scenes, owners(len(scenes), groups))}
    out: dict = {}
    for it in review.get("issues") or []:
        if severity and it.get("severity") != severity:
            continue
        o = own.get(it.get("scene"))
        if o is None:
            continue
        key = "sample" if o == "sample" else int(o[1:]) - 1
        out.setdefault(key, []).append(it)
    return out


def error_counts(review: dict) -> dict:
    """{scene_id: number of error issues}; the pipeline keeps per scene the version with fewer."""
    out: dict = {}
    for it in review.get("issues") or []:
        if it.get("severity") == "error":
            out[it["scene"]] = out.get(it["scene"], 0) + 1
    return out
