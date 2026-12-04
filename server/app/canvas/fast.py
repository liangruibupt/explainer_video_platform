"""Fast mode of the Canvas renderer (docs/CANVAS_MODES_CONTRACT.md §4).

The old single-call path (llm.scene_html: one Opus call per scene, 4 in parallel), now
written against a cached style preset kit (ctx.style + ctx.kit_js) and the beats, followed
by ONE global review whose error scenes get ONE rewrite call each.

ensure_kit(ctx, preset_id)   -> fills ctx.style / ctx.kit_js from the preset cache
                                (presets.load_kit), else design.make_kit
write_codes(ctx)             -> {sid: draw() source or None}; writes scenes_code/<sid>.js
review_and_fix(ctx, codes)   -> (codes, summary); writes review/global.json, review/final.json
"""
from __future__ import annotations

import json
import os
import time
from concurrent.futures import ThreadPoolExecutor, wait
from pathlib import Path
from typing import TYPE_CHECKING

from . import page as P

if TYPE_CHECKING:
    from .workers import WorkContext

CODE_TOKENS = 16000        # max_tokens of one scene call (one draw() of <= ~200 lines)
FIX_AT = (0.25, 0.6, 0.95)  # scene progress rendered to accept a rewrite (no draw() error)
FIX_STILLS = 4              # stills of the scene sent with a rewrite call (from the review)
MAX_PARALLEL = 8            # Opus calls at once (all scenes of a 60 s video in one wave)
FIX_BUDGET = 45.0           # seconds for the rewrite phase of review_and_fix
# Opus 5.5 thinks adaptively by default (~30 s before the first code token of a scene);
# output_config.effort "low" skips that: ~19 s instead of ~55 s per scene (measured).
# EVP_FAST_EFFORT="" sends plain llm.ask / llm.ask_images calls (the model's default effort).
EFFORT = os.environ.get("EVP_FAST_EFFORT", "low").strip()
_EFFORT_OK = {"ok": True}   # flips to False once Bedrock rejects output_config

RULES_TAIL = """
- No reference scene exists: every scene is written separately, so the kit helpers, the
  style.json type sizes, colours and the transition rule are what make the video consistent.
  Follow them exactly; do not invent a second look.
- Fill the usable box (T.k.safe): the main diagram spans most of its width and the height
  between the title and the caption zone; do not leave the lower half of the frame empty.
- Every word the viewer must read uses at least T.k.font('label'); 'small' only for
  decorative tags such as hash digits or tick marks.
- Only state facts given in the scene brief or common knowledge; no invented numbers."""

SYSTEM_TAIL = """
## style.json
__STYLE__

## Kit API (T.k.<name>; the functions kit.js defines)
__KIT_API__

## kit.js (T.k = makeKit(T))
```js
__KIT__
```

Return ONLY the source of one function, starting with "function draw(", no prose, no code
fence. Keep it under about 200 lines: use the kit instead of repeating drawing code."""

NO_KIT_NOTE = """
No design kit is available for this video: T.k is empty and T.style may be empty. Draw with
plain Canvas calls (titles >= H*0.055, labels >= H*0.03, T.font, the T colours). For beats,
compute their timing from the frame numbers given in the scene brief."""


def _llm():
    from .. import llm
    return llm


def _say(log, msg: str):
    if log:
        log(msg)


# ---------------------------------------------------------------- kit

def ensure_kit(ctx: "WorkContext", preset_id: str | None, log=None) -> str:
    """Fill ctx.style / ctx.kit_js when they are empty: the preset's cached kit
    (presets.load_kit), else design.make_kit with that preset (contract §4: should not
    happen). Writes design/style.json + design/kit.js so the job dir shows what was used.
    Returns "ctx" (already set), "cache", "make_kit" or "none"."""
    if ctx.kit_js:
        return "ctx"
    from . import presets
    how = "none"
    pid = preset_id or getattr(presets, "DEFAULT_ID", None)
    try:
        if pid and getattr(presets, "has_kit", None) and presets.has_kit(pid):
            ctx.style, ctx.kit_js = presets.load_kit(pid)
            how = "cache"
    except (KeyError, OSError, ValueError) as e:
        _say(log, f"快速模式：画风 {pid} 的缓存 kit 读取失败（{e}）")
    if how == "none":
        from . import design
        mk = getattr(design, "make_kit", None)
        if mk is not None:
            try:
                preset = presets.get_preset(pid) if pid else None
            except KeyError:
                preset = None
            _say(log, f"快速模式：画风 {pid} 没有缓存 kit，现场生成")
            ctx.style, ctx.kit_js = mk(ctx, preset, log=log)
            how = "make_kit"
        else:
            _say(log, "快速模式：没有可用的 kit，分镜用纯 Canvas 绘制")
    if how != "none":
        dd = Path(ctx.d) / "design"
        dd.mkdir(parents=True, exist_ok=True)
        (dd / "style.json").write_text(json.dumps(ctx.style, ensure_ascii=False, indent=1))
        (dd / "kit.js").write_text(ctx.kit_js)
    return how


# ---------------------------------------------------------------- prompts

def draw_contract() -> str:
    """The draw() contract of the scene sub-agents (workers.WORKER_SYSTEM '## draw()
    contract' section), adapted: no reference scene, one scene per call."""
    from .workers import WORKER_SYSTEM
    s = WORKER_SYSTEM
    i, j = s.find("## draw() contract"), s.find("## Tools and workflow")
    body = s[i:j].strip() if i >= 0 and j > i else s
    body = body.replace(" Match the reference scene's look and density.", "")
    body = body.replace("- Only state facts given in the scene brief or common knowledge; no "
                        "invented numbers.\n", "")
    return body + RULES_TAIL


def api_lines(style: dict, kit_js: str) -> str:
    """Kit API list as the scene sub-agents see it: style.kit_api, else design.REQUIRED_API."""
    api = list((style or {}).get("kit_api") or [])
    if not api and kit_js:
        from .design import REQUIRED_API
        api = REQUIRED_API
    return "\n".join(f"- {a.get('sig') or a.get('name')}: {a.get('desc', '')}"
                     for a in api if isinstance(a, dict)) or "(no kit)"


def system_prompt(ctx: "WorkContext") -> str:
    """One system prompt shared by every scene call of the job."""
    if not ctx.kit_js:
        llm = _llm()
        return llm.SCENE_SYSTEM + "\n" + NO_KIT_NOTE
    head = ("You write ONE JavaScript function that draws one scene of a narrated explainer "
            "video on a Canvas 2D context, frame by frame. A headless browser calls draw() for "
            "every frame and screenshots it. The other scenes are written in parallel with the "
            "same style.json and kit.\n\n")
    style = {k: v for k, v in (ctx.style or {}).items() if k != "kit_api"}
    out = head + draw_contract() + "\n" + SYSTEM_TAIL
    out = out.replace("__STYLE__", json.dumps(style, ensure_ascii=False, indent=1))
    out = out.replace("__KIT_API__", api_lines(ctx.style, ctx.kit_js))
    return out.replace("__KIT__", ctx.kit_js, 1)  # code last: never parsed for placeholders


def scene_brief(ctx: "WorkContext", i: int) -> str:
    """User turn of scene i: canvas, the scene, its beats with frames, its facts, the
    neighbouring titles and the image / clip / background notes."""
    llm = _llm()
    from .workers import BG_NOTE
    s = ctx.scenes[i]
    sid, n = s["id"], int(ctx.frames[i])
    facts = {f.get("id"): f for f in (ctx.facts or {}).get("facts") or []}
    brief = {k: s.get(k) for k in ("id", "title", "narration", "visual", "layout_hint")
             if s.get(k)}
    brief["frames"] = n
    brief["seconds"] = round(n / P.FPS, 1)
    brief["position"] = f"scene {i + 1} of {len(ctx.scenes)}"
    beats = [{"word": b["word"], "cue": b.get("cue", ""), "frame": int(b["frame"])}
             for b in ctx.beats or [] if b.get("scene") == sid]
    if not beats:  # no timing (e.g. no captions): the planned beats with no frame
        beats = [{"word": b.get("word"), "cue": b.get("cue", ""), "frame": None}
                 for b in s.get("beats") or [] if isinstance(b, dict) and b.get("word")]
    if beats:
        brief["beats"] = beats
    claims = [facts[x]["claim"] for x in s.get("facts") or [] if x in facts]
    if claims:
        brief["facts"] = claims
    prev_t = ctx.scenes[i - 1].get("title", "") if i > 0 else "(none: this is the first scene)"
    next_t = (ctx.scenes[i + 1].get("title", "") if i + 1 < len(ctx.scenes)
              else "(none: this is the last scene)")
    parts = [f"Canvas W={ctx.width} H={ctx.height}, {P.FPS} fps.",
             f"Previous scene: {prev_t}\nNext scene: {next_t}",
             "### Scene\n" + json.dumps(brief, ensure_ascii=False, indent=1)]
    if beats and ctx.kit_js:
        parts.append("Beats: start each cue at T.k.beatAt(word, fallbackFrame) (the frames above "
                     "are where the narrator says the word; T.sceneBeats has them too).")
    if ctx.bg_data_url:
        parts.append(BG_NOTE)
    if sid in (ctx.images or {}):
        parts.append(llm.IMG_NOTE.format(
            sid=sid, place=(s.get("illustration") or {}).get("place", "background")))
    if sid in (ctx.clips or {}):
        parts.append(llm.CLIP_SCENE_NOTE)
    if ctx.context:
        parts.append("Context every scene needs:\n" + ctx.context)
    parts.append(f"Write the draw() of scene {sid} now.")
    return "\n\n".join(parts)


def _extract(text: str) -> str:
    """The draw() source in a reply ('' when there is none)."""
    t = text or ""
    k = t.find("function draw(")
    if k < 0:
        return ""
    src = t[k:]
    return src[: src.rfind("}") + 1]


def _stream(system: str, user: str, images: list | None, max_tokens: int, effort: str) -> str:
    """llm.ask / llm.ask_images with output_config.effort (Bedrock additionalModelRequestFields).
    Raises llm.CutOff (with .text) when the reply hits max_tokens, like llm.ask."""
    from botocore.exceptions import ClientError
    llm = _llm()
    content = [{"image": {"format": "jpeg", "source": {"bytes": llm.small_jpeg(b, 960)}}}
               for b in images or []]
    content.append({"text": user})
    kw = dict(modelId=llm.MODEL_ID, system=[{"text": system}],
              messages=[{"role": "user", "content": content}],
              inferenceConfig={"maxTokens": max_tokens})
    try:
        r = llm._bedrock().converse_stream(
            **kw, additionalModelRequestFields={"output_config": {"effort": effort}})
    except ClientError as e:
        if "output_config" not in str(e) and "effort" not in str(e):
            raise
        _EFFORT_OK["ok"] = False  # this model has no effort control: plain calls from now on
        r = llm._bedrock().converse_stream(**kw)
    parts, stop = [], None
    for ev in r["stream"]:
        if "contentBlockDelta" in ev:
            parts.append(ev["contentBlockDelta"]["delta"].get("text", ""))
        elif "messageStop" in ev:
            stop = ev["messageStop"].get("stopReason")
    text = "".join(parts)
    if stop == "max_tokens":
        raise llm.CutOff(f"model output was cut off at {max_tokens} tokens", text)
    return text


def _ask(system: str, user: str, images: list | None = None) -> str:
    """One Opus call (effort EFFORT when set); a reply cut off at max_tokens still yields what
    was written (the check then reports the broken source)."""
    llm = _llm()
    try:
        if EFFORT and _EFFORT_OK["ok"]:
            return _stream(system, user, images, CODE_TOKENS, EFFORT)
        if images:
            return llm.ask_images(system, user, images, max_tokens=CODE_TOKENS)
        return llm.ask(system, user, max_tokens=CODE_TOKENS)
    except ValueError as e:
        if "cut off" not in str(e):
            raise
        return getattr(e, "text", "") or ""


# ---------------------------------------------------------------- write_codes

def _write_one(ctx: "WorkContext", system: str, i: int, log) -> tuple[str | None, dict]:
    s = ctx.scenes[i]
    sid = s["id"]
    user = scene_brief(ctx, i)
    info = {"calls": 0, "problems": [], "status": "fallback"}
    t0 = time.time()
    src = ""
    for attempt in (1, 2):
        try:
            info["calls"] += 1
            src = _extract(_ask(system, user))
        except Exception as e:  # noqa: BLE001 - this scene falls back, the others go on
            info["problems"] = [f"model call failed: {e}"[:300]]
            break
        probs = P.check_js(src) if src else ["no function draw( in the reply"]
        info["problems"] = probs
        if not probs:
            info["status"] = "ok" if attempt == 1 else "rewritten"
            break
        _say(log, f"快速模式：{sid} 代码检查未通过（{len(probs)} 处），"
                  + ("重写一次" if attempt == 1 else "退回标题卡"))
        user = (scene_brief(ctx, i) + "\n\n## Your previous draw() failed the static check\n"
                + "\n".join(f"- {p}" for p in probs)
                + ("\n```js\n" + src[:20000] + "\n```" if src else "")
                + "\nFix every problem and return the whole draw() again (shorter if it was "
                  "cut off).")
    info["seconds"] = round(time.time() - t0, 1)
    return (src if info["status"] != "fallback" else None), info


def write_codes(ctx: "WorkContext", log=None,
                max_parallel: int | None = None) -> dict[str, str | None]:
    """One Opus call per scene with style.json, the kit API and kit.js source, the scene's
    beats with frames, its facts and the neighbouring titles. All scenes run in ONE wave:
    max_parallel defaults to the number of scenes, capped at MAX_PARALLEL (a 60 s video has
    5-7 scenes). A draw() that fails page.check_js is rewritten once with the problems; still
    failing -> None (title card). Writes scenes_code/<sid>.js (removed for None) and the
    per-scene report review/write_codes.json. Returns {sid: draw source or None}."""
    system = system_prompt(ctx)
    n = len(ctx.scenes)
    if not n:
        return {}
    workers = min(max_parallel or n, MAX_PARALLEL, n)
    with ThreadPoolExecutor(max_workers=max(1, workers)) as ex:
        results = list(ex.map(lambda i: _write_one(ctx, system, i, log), range(n)))
    d = Path(ctx.d)
    cd = d / "scenes_code"
    cd.mkdir(parents=True, exist_ok=True)
    codes, report = {}, {}
    for s, (src, info) in zip(ctx.scenes, results):
        sid = s["id"]
        codes[sid] = src
        report[sid] = info
        f = cd / f"{sid}.js"
        if src:
            f.write_text(src)
        else:
            f.unlink(missing_ok=True)
    rd = d / "review"
    rd.mkdir(parents=True, exist_ok=True)
    (rd / "write_codes.json").write_text(json.dumps(report, ensure_ascii=False, indent=1))
    bad = [s for s, c in codes.items() if not c]
    _say(log, f"快速模式：{n - len(bad)}/{n} 段代码完成" + (f"，回退标题卡: {bad}" if bad else ""))
    return codes


# ---------------------------------------------------------------- review_and_fix

def _errors(issues: list, severity: str = "error") -> dict:
    out: dict = {}
    for it in issues or []:
        if it.get("severity") == severity:
            out.setdefault(it.get("scene"), []).append(it)
    return out


def _scene_stills(ctx: "WorkContext", rv: dict, sid: str) -> list[bytes]:
    """PNG bytes of the review stills of one scene (review/stills/r_<frame>.png)."""
    sd = Path(ctx.d) / "review" / "stills"
    out = []
    for st in rv.get("stills") or []:
        if st.get("scene") == sid:
            p = sd / f"r_{int(st['frame']):05d}.png"
            if p.is_file():
                out.append(p.read_bytes())
    return out[:FIX_STILLS]


def _fix_user(ctx: "WorkContext", i: int, code: str | None, issues: list, warns: list,
              n_images: int) -> str:
    sid = ctx.scenes[i]["id"]
    lines = [f"- {x.get('severity')} {x.get('kind')}: {x.get('detail')} -> 建议: {x.get('fix')}"
             for x in issues]
    parts = [scene_brief(ctx, i).rsplit("\n\n", 1)[0],
             "## Review of the whole video found errors in this scene\n" + "\n".join(lines)]
    if warns:
        parts.append("Minor notes (fix when cheap):\n" + "\n".join(
            f"- {x.get('kind')}: {x.get('detail')}" for x in warns))
    if n_images:
        parts.append(f"The {n_images} image(s) above are stills of the current version of this "
                     "scene from the review (in time order).")
    if code:
        parts.append("## Current draw()\n```js\n" + code + "\n```")
    else:
        parts.append("This scene has no working draw() yet (it showed the title card).")
    parts.append(f"Return the whole corrected draw() of scene {sid}: fix every error, keep "
                 "everything else as it is.")
    return "\n\n".join(parts)


def _accept(ctx: "WorkContext", sid: str, src: str) -> list[str]:
    """Problems of a rewrite: check_js, then a render of FIX_AT frames of the scene alone
    (any draw() error rejects it)."""
    probs = P.check_js(src) if src else ["no function draw( in the reply"]
    if probs:
        return probs
    n = ctx.frames_of(sid)
    frames = sorted({min(n - 1, max(0, round(p * (n - 1)))) for p in FIX_AT})
    pg = ctx.page([sid], {sid: src})
    try:
        _, errors = P.render_stills(pg, frames, Path(ctx.d) / "stills" / "fast_fix",
                                    ctx.width, ctx.height, prefix=f"{sid}_fix")
    except RuntimeError as e:
        return [str(e)[:400]]
    finally:
        Path(pg).unlink(missing_ok=True)
    return [f"f={e.get('f')}: {e.get('error')}" for e in errors][:6]


def review_and_fix(ctx: "WorkContext", codes: dict, log=None, max_parallel: int | None = None,
                   budget: float = FIX_BUDGET) -> tuple[dict, dict]:
    """One review.global_review of all scenes (one vision call; every scene is its own owner,
    so every scene boundary is checked); each scene with error issues gets ONE Opus call
    (with its review stills) that rewrites it, all in parallel (max_parallel defaults to the
    number of error scenes, capped at MAX_PARALLEL); the rewrite replaces the old code only
    when it passes check_js and renders FIX_AT frames without a draw() error. The rewrite
    phase (calls + acceptance renders) gets `budget` seconds: a scene not done by then keeps
    its original code (kept "timeout"; its late result is ignored). No second review.
    Writes review/sheet.jpg + review/global.json (global_review), review/final.json (same
    fields as the fine mode: issues, errors_before, errors_left, fixed, warns, kept, summary,
    plus mode, rounds, addressed) and the kept scenes_code/<sid>.js.
    errors_left counts the errors of scenes NOT replaced; a replaced scene's errors are moved
    to "addressed" (fixed but not re-reviewed). Returns (codes, final.json object)."""
    from . import review
    ids = [s["id"] for s in ctx.scenes]
    groups = [[i] for i in range(len(ids))]
    codes = dict(codes)
    t_start = time.time()
    rv = review.global_review(ctx, codes, groups, log=log)
    t_review = time.time() - t_start
    issues = rv.get("issues") or []
    errs = {k: v for k, v in _errors(issues).items() if k in ids}
    warns_by = _errors(issues, "warn")
    system = system_prompt(ctx)

    def one(sid):
        i = ids.index(sid)
        t0 = time.time()
        imgs = _scene_stills(ctx, rv, sid)
        try:
            src = _extract(_ask(system, _fix_user(ctx, i, codes.get(sid), errs[sid],
                                                   warns_by.get(sid, []), len(imgs)), imgs))
        except Exception as e:  # noqa: BLE001 - a failed rewrite keeps the old code
            return sid, None, [f"model call failed: {e}"[:300]], time.time() - t0
        return sid, src, _accept(ctx, sid, src), time.time() - t0

    kept, fix_report = {}, {}
    t_fix = 0.0
    if errs:
        _say(log, f"快速模式：{len(errs)} 段有 error，并行各重写一次（限时 {budget:.0f} 秒）")
        t0 = time.time()
        workers = min(max_parallel or len(errs), MAX_PARALLEL, len(errs))
        ex = ThreadPoolExecutor(max_workers=max(1, workers))
        futs = {ex.submit(one, sid): sid for sid in errs}
        done, late = wait(futs, timeout=max(0.0, budget))
        ex.shutdown(wait=False, cancel_futures=True)  # late calls finish unseen
        t_fix = time.time() - t0
        for fu in done:
            sid, src, probs, secs = fu.result()
            ok = bool(src) and not probs
            kept[sid] = "revised" if ok else "original"
            fix_report[sid] = {"accepted": ok, "problems": probs, "seconds": round(secs, 1)}
            if ok:
                codes[sid] = src
            else:
                _say(log, f"快速模式：{sid} 的重写未通过（{'; '.join(probs)[:200]}），保留原版")
        for fu in late:
            sid = futs[fu]
            kept[sid] = "timeout"
            fix_report[sid] = {"accepted": False, "problems": [f"超过 {budget:.0f} 秒时限"],
                               "seconds": round(t_fix, 1)}
            _say(log, f"快速模式：{sid} 的重写超时，保留原版")
    revised = {s for s, k in kept.items() if k == "revised"}
    final_issues = [x for x in issues if x.get("scene") not in revised]
    addressed = [x for x in issues if x.get("scene") in revised]
    before = sum(len(v) for v in errs.values())
    left = sum(len(v) for k, v in errs.items() if k not in revised)
    warns = sum(1 for x in final_issues if x.get("severity") == "warn")
    cd = Path(ctx.d) / "scenes_code"
    cd.mkdir(parents=True, exist_ok=True)
    for sid in revised:
        (cd / f"{sid}.js").write_text(codes[sid])
    summary = {"issues": final_issues, "errors_before": before, "errors_left": left,
               "fixed": before - left, "warns": warns, "kept": kept,
               "summary": rv.get("summary", ""), "mode": "fast", "rounds": 1,
               "addressed": addressed, "rewrites": fix_report,
               "parse_error": rv.get("parse_error"),
               "seconds": {"review": round(t_review, 1), "rewrite": round(t_fix, 1),
                           "total": round(time.time() - t_start, 1)}, "budget": budget}
    rd = Path(ctx.d) / "review"
    rd.mkdir(parents=True, exist_ok=True)
    (rd / "final.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1))
    if not before:
        msg = f"无 error，{warns} 个 warn"
    else:
        msg = (f"{before} 个 error，重写成功 {len(revised)}/{len(errs)} 段，{warns} 个 warn"
               + (f"，{left} 个 error 未解决" if left else ""))
    _say(log, "快速模式统一检查：" + msg)
    summary["note"] = msg
    return codes, summary
