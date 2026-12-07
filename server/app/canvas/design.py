"""Design sample of the Canvas agent pipeline (docs/CANVAS_AGENTS_CONTRACT.md §7).

One Opus call picks the sample scene and writes the design contract every scene sub-agent
follows: design/style.json (palette, type scale, safe area, transition and motion rules,
motifs, kit API), design/kit.js (the shared drawing kit, `function makeKit(T)`, exposed to
draw() as T.k) and the sample scene's draw(). Then:

  check_js(kit, 'kit') + check_js(draw)   static problems
  kit probe                               a probe page calls every kit function and checks
                                          what the required ones return (render_stills errors)
  5 stills + beat stills -> ask_images    visible defects as [{severity, kind, detail, fix}]

Any error -> one rewrite with the problems (2 rounds at most); the round with fewer errors is
kept. Human notes from sample_review (`feedback`) go into the prompt with top priority, next to
the previous version they were written about.

A round with no error ends the design (no second round for warnings).

make_design(ctx, log, feedback, preset, cached) writes design/style.json, design/kit.js,
design/sample.json, design/sample_<frame>.png, design/sample_sheet.jpg and
scenes_code/<sample_id>.js, and sets ctx.style / ctx.kit_js to the kept round. With
cached=(style, kit_js) from the preset cache (docs/CANVAS_MODES_CONTRACT.md §3) round 1 skips
STEP 1 and only writes the sample draw(); the kit is rewritten only when the checks blame it.
make_kit(ctx, preset) runs STEP 1 alone (style.json + kit.js, checked) for the preset cache.
A preset's kit_extras are merged into kit.js by code (merge_extras), not copied by the model.

estimate_frames / estimate_beats give scene frames and beat frames from the narration text
before Polly runs (fine mode designs in parallel with narration); estimate_error compares them
with durations.json.
"""
from __future__ import annotations

import json
import re
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

from .. import llm
from . import page

if TYPE_CHECKING:  # part D defines WorkContext in workers.py (§8.0)
    from .workers import WorkContext

MAX_ROUNDS = 2
STILL_P = (0.1, 0.3, 0.5, 0.75, 0.95)
BEAT_AFTER = 8          # beat stills are taken this many frames after the beat
MAX_BEAT_STILLS = 4

# Kit functions every kit.js must return (contract §7 plus the helpers this part adds:
# beatAt, font, safe). Signatures are fixed here so sub-agents can call them blind.
REQUIRED_API = [
    {"name": "title", "sig": "title(ctx, text, opts) -> {x, y, w, h}",
     "desc": "scene heading at the top-left safe margin; opts {f, sub, align, color}; with f it enters per the transition rule"},
    {"name": "panel", "sig": "panel(ctx, text|lines, x, y, opts) -> {x, y, w, h}",
     "desc": "text in a rounded panel sized from measureText; wraps to opts.maxW (total panel width); opts {size, weight, maxW, pad, align, anchor:'tl'|'center', fill, stroke, color, alpha, radius}"},
    {"name": "label", "sig": "label(ctx, text, x, y, opts) -> {x, y, w, h}",
     "desc": "one short text without a panel; opts {size, weight, color, align, baseline, alpha}"},
    {"name": "arrow", "sig": "arrow(ctx, x1, y1, x2, y2, opts)",
     "desc": "straight arrow drawn up to opts.t (0..1 progress); opts {t, color, width, head, dash}"},
    {"name": "ease", "sig": "ease(t, kind) -> 0..1", "desc": "easing; kind default style.motion.ease; ease(0)=0, ease(1)=1"},
    {"name": "reveal", "sig": "reveal(f, at, dur) -> 0..1", "desc": "eased progress of an element that starts at frame at and takes dur frames"},
    {"name": "beat", "sig": "beat(word) -> frame | null", "desc": "frame of that beat word in the current scene (T.sceneBeats)"},
    {"name": "beatAt", "sig": "beatAt(word, fallback) -> frame", "desc": "beat(word) - style.motion.beat_lead_frames, or fallback when the word has no beat"},
    {"name": "enter", "sig": "enter(f) -> 0..1", "desc": "scene-level alpha of the entrance (0 at f=0, 1 after in_frames)"},
    {"name": "exit", "sig": "exit(f, n) -> 0..1", "desc": "scene-level alpha of the exit (1 until n-out_frames, ~0 at the last frame)"},
    {"name": "rand", "sig": "rand(seed) -> () => [0, 1)", "desc": "seeded PRNG (Math.random is banned)"},
    {"name": "wrap", "sig": "wrap(ctx, text, maxW) -> [lines]", "desc": "wraps with the CURRENT ctx.font: CJK per character, latin per word; never drops characters"},
    {"name": "font", "sig": "font(kind, weight) -> css font string", "desc": "kind = title|subtitle|label|small (style.type fractions of H) or a px number"},
    {"name": "safe", "sig": "safe(ctx) -> {x0, y0, x1, y1, w, h}", "desc": "usable box: margins, and y1 above the caption zone"},
]
REQUIRED = [a["name"] for a in REQUIRED_API]

DEFAULT_STYLE = {
    "theme": dict(page.DEFAULT_THEME),
    "type": {"title": 0.06, "subtitle": 0.042, "label": 0.032, "small": 0.026},
    "safe": {"caption_bottom": 0.16, "margin_x": 0.06, "margin_top": 0.07},
    "transition": {"in_frames": 12, "out_frames": 10, "enter": "fade+rise 24px", "exit": "fade",
                   "rule": "每段从空白背景开始，结尾 out_frames 内淡出全部元素"},
    "motion": {"reveal_by": 0.6, "ease": "easeOutCubic", "beat_lead_frames": 4},
    "motifs": [],
    "kit_api": [],
    "notes": "",
}
# (low, high) clamps of the numeric style fields
CLAMP = {
    "type": {"title": (0.045, 0.09), "subtitle": (0.032, 0.065), "label": (0.026, 0.05),
             "small": (0.022, 0.04)},
    "safe": {"caption_bottom": (0.14, 0.22), "margin_x": (0.03, 0.12), "margin_top": (0.03, 0.14)},
    "transition": {"in_frames": (6, 30), "out_frames": (6, 24)},
    "motion": {"reveal_by": (0.3, 0.6), "beat_lead_frames": (0, 12)},
}
INT_FIELDS = {("transition", "in_frames"), ("transition", "out_frames"),
              ("motion", "beat_lead_frames")}
HEX = re.compile(r"^#[0-9a-fA-F]{6}$|^#[0-9a-fA-F]{3}$")

ISSUE_KINDS = ("clipped", "overlap", "empty", "unreadable", "too_small", "caption_zone",
               "wrong_content", "beat_missed", "static", "style", "kit", "code", "other")


@dataclass
class Design:
    style: dict
    kit_js: str
    sample_id: str
    sample_code: str
    rounds: int
    issues: list
    timings: dict = field(default_factory=dict)   # {round<k>: {stage: s}, total: s}


# ---- prompt --------------------------------------------------------------------------------

def _draw_rules() -> str:
    """The draw() contract of llm.SCENE_SYSTEM (signature .. before its 'Return ONLY' line)."""
    s = llm.SCENE_SYSTEM
    i, j = s.find("Signature"), s.find("Return ONLY")
    return s[i:j].strip() if i >= 0 and j > i else s


def _api_text() -> str:
    return "\n".join(f"  {a['sig']}  -- {a['desc']}" for a in REQUIRED_API)


DESIGN_SYSTEM = """You are the art director AND the lead engineer of a narrated explainer video
drawn frame by frame on a Canvas 2D context. Several engineers will later write the other
scenes IN PARALLEL, each seeing only your three deliverables, so your work is what keeps the
whole video consistent. Write:

1. style.json: the design contract (palette, type scale, safe area, transition and motion
   rules, motifs, kit API).
2. kit.js: the shared drawing library, `function makeKit(T) { ...; return { ... }; }`. The page
   calls it once; draw() gets the result as T.k. Every scene uses it, so it must be solid,
   general and reusable: no scene-specific content, no hard-coded coordinates of one scene.
3. The SAMPLE scene's draw(): the reference every engineer copies for look, density, pacing
   and how to use the kit. It must use T.k for all text, panels, arrows, timing and motifs.

## draw() contract (also binds every kit function)
""" + "__DRAW_RULES__" + """
- Inside draw() T also has: T.style (style.json), T.k (the kit), T.sceneBeats
  ([{word, cue, frame}] of the current scene), T.scene (scene id).
- Beats: each beat's cue (what appears/changes on screen at that word of the narration) must
  start at T.k.beatAt(word, fallbackFrame), i.e. a few frames before the word is spoken. The
  fallback is used when the word has no timing; pick it from scene progress.
- Transition rule: every scene starts from the empty background and fades ALL its elements out
  in its last out_frames frames (multiply everything by T.k.exit(f, n)); elements enter with
  T.k.enter / T.k.reveal. Nothing carries over between scenes.

## kit.js requirements
- Same restrictions as draw(): pure functions of their arguments; no Math.random, Date, timers,
  DOM, document/window, network, image loading, eval; no state that changes between calls.
  Get the canvas size from ctx.canvas.width / ctx.canvas.height (or W/H arguments).
- Read every size and colour from T.style / T theme colours (T.bg, T.ink, T.dim, T.accent,
  T.accent2, T.font); type sizes = H * T.style.type[kind].
- save/restore the context in every helper; never leave globalAlpha, font, textAlign,
  lineWidth or transforms changed for the caller.
- It MUST return at least these functions with exactly these signatures:
""" + "__API__" + """
- panel and label measure their text (ctx.measureText) and size the panel from the longest
  wrapped line plus padding; panel's total width never exceeds opts.maxW; text never leaves
  its panel. wrap(ctx, text, maxW) wraps Chinese per character and latin per word, keeps
  every character, and treats '\\n' as a line break.
- Easing and alpha helpers clamp to 0..1. enter/exit follow style.transition.
- Add 3-6 MOTIF helpers specific to this topic (the recurring visual objects of the video,
  e.g. a token chip, a GPU block, a memory bar), each as a function of (ctx, x, y, size or w/h,
  opts) with an opts.t / opts.alpha for animation. List each in style.motifs and kit_api.
  Motifs make the scenes look like one video: design them carefully, keep them simple.
- Optional extra helpers (a progress bar, a bracket, a highlight underline, a step dot list,
  a counter) are welcome when the storyboard needs them several times.
- SIZE BUDGET: kit.js at most __KIT_LINES__ lines and __KIT_CHARS__ characters; one short comment
  line per function, no examples, no dead code. Compact helpers beat clever ones.

## style.json format
{"theme": {"bg": "#rrggbb", "ink": "#rrggbb", "dim": "#rrggbb", "accent": "#rrggbb",
           "accent2": "#rrggbb", "font": "css font family list with a CJK font"},
 "type": {"title": 0.06, "subtitle": 0.042, "label": 0.032, "small": 0.026},
 "safe": {"caption_bottom": 0.16, "margin_x": 0.06, "margin_top": 0.07},
 "transition": {"in_frames": 12, "out_frames": 10, "enter": "fade+rise 24px", "exit": "fade",
                "rule": "每段从空白背景开始，结尾 out_frames 内淡出全部元素"},
 "motion": {"reveal_by": 0.6, "ease": "easeOutCubic", "beat_lead_frames": 4},
 "motifs": [{"name": "token", "helper": "tokenChip", "desc": "何时用、表示什么"}],
 "kit_api": [{"name": "title", "sig": "title(ctx, text, opts) -> {x, y, w, h}", "desc": "..."}],
 "notes": "其他约定（颜色含义、布局网格、密度等），中文"}
type values are fractions of H (title 0.05-0.08, label >= 0.03). kit_api lists EVERY function
kit.js returns, with its signature. Colours: one accent for the key idea, accent2 for the
contrasting idea; give each colour a fixed meaning in notes.

## Picking the sample scene
Choose the most information-dense scene that is neither the title card nor the recap/end
scene (many elements, beats, a diagram): if the kit can draw that one well, it can draw the
rest. Give the reason in one Chinese sentence.

## Output format
The work happens in two steps; the user turn says which one this is.
STEP 1 (design): return exactly these three sections, in this order:
=== SAMPLE ===
{"scene": "<scene id>", "reason": "..."}
=== STYLE ===
{ ...style.json... }
=== KIT ===
function makeKit(T) { ... }
STEP 2 (sample scene): style.json and kit.js are final and given to you; return only:
=== DRAW ===
function draw(ctx, f, n, W, H, T) { ... }
(the sample draw() at most __DRAW_LINES__ lines). Each section starts with its marker line; no
prose outside the sections, no code fences."""

KIT_LINES, KIT_CHARS = 240, 12000      # kit.js size budget given to the model (the 12 cached
                                        # preset kits were built with it; a generic kit fits)
DRAW_LINES = 200                        # sample draw() size budget
STEP_TOKENS = 32000                     # max_tokens of each design call
TERSE = ("\n\n## LENGTH LIMIT\nYour previous answer to this request ran past the output limit "
         "and was lost. Write it again MUCH shorter: kit.js at most 220 lines / 10000 "
         "characters, draw() at most 140 lines, one comment line per function at most, no "
         "examples, no repeated code.")


def design_system() -> str:
    return (DESIGN_SYSTEM.replace("__DRAW_RULES__", _draw_rules()).replace("__API__", _api_text())
            .replace("__KIT_LINES__", str(KIT_LINES)).replace("__KIT_CHARS__", str(KIT_CHARS))
            .replace("__DRAW_LINES__", str(DRAW_LINES)))


def _storyboard_text(ctx) -> str:
    bb = page.beats_by_scene(ctx.beats)
    rows = []
    for i, s in enumerate(ctx.scenes):
        n = ctx.frames[i]
        r = {"id": s["id"], "title": s.get("title", ""), "narration": s.get("narration", ""),
             "visual": s.get("visual", ""), "frames": n, "seconds": round(n / page.FPS, 1)}
        if s.get("layout_hint"):
            r["layout_hint"] = s["layout_hint"]
        beats = bb.get(s["id"]) or [{"word": b.get("word"), "cue": b.get("cue"), "frame": None}
                                    for b in s.get("beats") or []]
        if beats:
            r["beats"] = beats
        if s.get("facts"):
            r["facts"] = s["facts"]
        if s["id"] in (ctx.images or {}):
            r["illustration"] = (s.get("illustration") or {}).get("place", "background")
        if s["id"] in (ctx.clips or {}):
            r["clip"] = True
        rows.append(r)
    return json.dumps(rows, ensure_ascii=False, indent=1)


def _facts_text(facts: dict) -> str:
    if not facts:
        return ""
    lines = [f"- {x.get('id')}: {x.get('claim')}" for x in facts.get("facts") or []]
    head = str(facts.get("summary") or "")
    return "\n".join(x for x in [head] + lines if x)


EXTRAS_HEAD = "Texture / motif helpers of this preset"   # where presets.design_note lists kit_extras
EXTRAS_NOTE = ("These helpers of the preset are ADDED TO THE KIT BY CODE after you write "
               "kit.js and are callable as T.k.<name> with exactly these signatures. Do NOT "
               "write them in kit.js and do not list them in kit_api; call them from draw() for "
               "the preset's background, texture and motifs:\n")
MERGE_MARK = "// preset-extras:"
MERGE_SEP = "\n\n// helpers of the style preset (kit_extras), merged by code\n"
# Full-frame background helpers of the presets whose drawing depends only on their arguments
# (static for a seed). Redrawing them every frame is most of the capture time (paper-ink's
# paperFiber: ~1600 strokes and dots, 3x slower capture), so merge_extras wraps them: the first
# call with given arguments draws into an OffscreenCanvas, later calls drawImage it (same
# transform; the helper's own alphas, not the caller's globalAlpha, as when drawn directly).
STATIC_BG = ("paperFiber", "grain", "chalkDust", "flatBackdrop", "bgGrid", "vignette",
             "scanlines", "promoBackdrop")
MEMO_JS = r"""
  // cache of the static background helpers (design.STATIC_BG), keyed by their arguments
  function __memoBg(fn) {
    const cache = new Map();
    return function (ctx, W, H, ...rest) {
      if (typeof OffscreenCanvas === 'undefined' || !(W > 0) || !(H > 0)) return fn(ctx, W, H, ...rest);
      let key;
      try { key = JSON.stringify([W, H, rest]); } catch (e) { return fn(ctx, W, H, ...rest); }
      let c = cache.get(key);
      if (!c) {
        if (cache.size >= 8) return fn(ctx, W, H, ...rest);
        c = new OffscreenCanvas(Math.ceil(W), Math.ceil(H));
        fn(c.getContext('2d'), W, H, ...rest);
        cache.set(key, c);
      }
      ctx.save(); ctx.globalAlpha = 1; ctx.drawImage(c, 0, 0, Math.ceil(W), Math.ceil(H)); ctx.restore();
    };
  }"""
LEGACY_MARK = "// preset kit_extras merged by build_kits"   # older cache format (unmerged on load)
CACHE_NOTE = ("CACHED KIT: this style.json + kit.js are generated ONCE for the style preset and "
              "reused unchanged for videos on ANY topic (history, AI, math, business ...). So the "
              "motifs are the preset's generic visual vocabulary drawn in its look (e.g. a card, a "
              "tag/chip, a node, a bracket, a highlight mark, a step marker, a big-number callout); "
              "no topic-specific objects (no GPU, token, dynasty ...). The storyboard below is only "
              "a layout catalogue to design against. Each motif's helper field is ONE function "
              "name that kit.js returns.")


def _presets():
    from . import presets  # presets imports design: import lazily
    return presets


def _full_preset(preset: dict | None) -> bool:
    return bool(preset) and all(k in preset for k in _presets().REQUIRED)


def _preset_text(preset: dict) -> str:
    """The prompt block of a style preset: presets.design_note for a full preset (its kit_extras
    paragraph replaced by EXTRAS_NOTE, since merge_extras adds those helpers by code), else a
    JSON dump of the known fields (an ad-hoc partial preset)."""
    if _full_preset(preset):
        P = _presets()
        note = P.design_note(preset)
        i = note.find(EXTRAS_HEAD)
        if i >= 0:
            note = note[:i].rstrip()
        if (preset.get("kit_extras") or "").strip():
            note += "\n" + EXTRAS_NOTE + P.extras_summary(preset)
        return note
    keep = {k: preset[k] for k in ("name", "label", "desc", "theme", "type", "transition",
                                   "motion", "notes", "motifs") if k in preset}
    return "## Style preset (follow it: palette, type scale, transitions and mood; the human " \
        "notes above win where they disagree)\n" + json.dumps(keep or preset, ensure_ascii=False,
                                                             indent=1)[:4000]


def extras_api(preset: dict | None) -> list[dict]:
    """kit_api rows of a preset's kit_extras helpers (rng excluded): name, sig, desc."""
    src = (preset or {}).get("kit_extras") or ""
    if not src.strip():
        return []
    rows, last = [], ""
    for line in src.splitlines():
        s = line.strip()
        m = re.match(r"function\s+([A-Za-z_$][\w$]*)\s*\(([^)]*)\)", s)
        if m and m.group(1) != "rng":
            rows.append({"name": m.group(1), "sig": f"{m.group(1)}({m.group(2)})",
                         "desc": ("画风预置 " + str(preset.get("id") or "") + "：" + last)[:300]})
        last = ((last + " " if last else "") + s[2:].strip()) if s.startswith("//") else ""
    return rows


def merge_extras(kit_js: str, preset: dict | None) -> str:
    """kit.js with the preset's kit_extras merged in by code: the model's makeKit is renamed
    __modelKit, the extras become __presetKit, and a new makeKit returns both objects merged
    (missing helpers added, a name clash -> the preset's helper). Idempotent: an already merged
    kit (this format or the older build_kits one, LEGACY_MARK) is unmerged first, so the
    extras are in the result exactly once; kit_js unchanged without extras or without a
    makeKit(T)."""
    src = (preset or {}).get("kit_extras") or ""
    if not src.strip() or not kit_js:
        return kit_js
    kit_js = unmerge_extras(kit_js)
    names = _presets().extras_names(src)
    base, hit = re.subn(r"function\s+makeKit\s*\(\s*T\s*\)", "function __modelKit(T)", kit_js,
                        count=1)
    if not names or not hit:
        return kit_js
    pid = re.sub(r"[^\w-]", "", str(preset.get("id") or "preset"))
    memo = [n for n in names if n in STATIC_BG]
    ret = ", ".join(f"{n}: __memoBg({n})" if n in memo else n for n in names)
    return (base.rstrip() + MERGE_SEP + "function __presetKit(T) {\n" + src.rstrip()
            + (MEMO_JS if memo else "")
            + "\n  return { " + ret
            + " };\n}\n\nfunction makeKit(T) {\n  " + MERGE_MARK + " " + pid
            + " (preset helpers win on a name clash)\n"
            "  return Object.assign({}, __modelKit(T), __presetKit(T));\n}\n")


def _unmerge_legacy(kit_js: str) -> str:
    """The model's kit of the older build_kits merge: `function makeKit(T) {` + the indented
    `function __baseKit(T)` + LEGACY_MARK + the extras + `return Object.assign(...)`."""
    head = "function makeKit(T) {\n"
    i = kit_js.find(LEGACY_MARK)
    if not kit_js.startswith(head) or i < 0:
        return kit_js
    body = kit_js[len(head): kit_js.rfind("\n", 0, i)]
    body = "\n".join(x[2:] if x.startswith("  ") else x for x in body.splitlines())
    return re.sub(r"function __baseKit\(T\)", "function makeKit(T)", body, count=1).strip() + "\n"


def unmerge_extras(kit_js: str) -> str:
    """The model's own kit.js of a merge_extras result (what a rewrite prompt shows); also
    undoes the older build_kits merge (LEGACY_MARK). Anything else is returned unchanged."""
    kit_js = kit_js or ""
    if LEGACY_MARK in kit_js:
        kit_js = _unmerge_legacy(kit_js)
    i = kit_js.find(MERGE_SEP)
    if MERGE_MARK not in kit_js or i < 0:
        return kit_js
    return re.sub(r"function __modelKit\(T\)", "function makeKit(T)", kit_js[:i], count=1)


def finish_style(raw: dict | None, base: dict | None, preset: dict | None,
                 kit_names: list[str] | None = None) -> dict:
    """normalize_style + the preset's kit_extras helpers in kit_api + style["preset"] = id.
    With a full preset its theme, type and the clamped transition / motion values (and the
    ease) are pinned: the model's values never win, so every job's style.json uses the
    preset's colours and type scale. kit_extras helpers and the REQUIRED functions are never
    motifs (their signatures are not (ctx, x, y, size, opts)). With kit_names (the function
    names T.k has at runtime, see kit_names()) motif and kit_api names the kit does not
    return are dropped (REQUIRED stay: the probe reports them)."""
    st = normalize_style(raw, base)
    ex = extras_api(preset)
    mine = {a["name"] for a in ex}   # the preset's helper wins a clash: list its signature
    st["motifs"] = [m for m in st["motifs"] if m["helper"] not in mine
                    and m["helper"] not in REQUIRED]
    st["kit_api"] = [a for a in st["kit_api"] if a["name"] not in mine] + ex
    if _full_preset(preset):
        seed = seed_style(preset)
        for grp in ("theme", "type"):
            st[grp] = dict(seed[grp])
        for grp in ("transition", "motion"):
            for k in CLAMP[grp]:
                st[grp][k] = seed[grp][k]
        st["motion"]["ease"] = seed["motion"].get("ease", st["motion"].get("ease"))
        head = f"画风预置 {preset['id']}（{preset['name']}）"
        if head not in st["notes"]:
            st["notes"] = (head + "：" + str(preset.get("summary") or "") + "\n"
                           + st["notes"])[:2000]
    if kit_names is not None:
        have = set(kit_names)
        st["motifs"] = [m for m in st["motifs"] if m["helper"] in have]
        st["kit_api"] = [a for a in st["kit_api"] if a["name"] in have or a["name"] in REQUIRED]
    if (preset or {}).get("id"):
        st["preset"] = str(preset["id"])
    return st


def design_user(ctx, feedback: list[str] | None = None, previous: dict | None = None,
                issues: list | None = None, sample_id: str = "", *, stage: str = "kit",
                frozen: dict | None = None, preset: dict | None = None) -> str:
    """The user turn of one design step. stage "kit" (STEP 1: SAMPLE + STYLE + KIT) or "draw"
    (STEP 2: the sample draw() with frozen = {style, kit_js} final). Holds the canvas,
    storyboard, facts, notes for images/clips/background, the human feedback (top priority)
    with the version it was written about, a style preset (below the human notes), and on a
    rewrite the previous round's problems."""
    W, H = ctx.width, ctx.height
    parts = []
    if feedback:
        parts.append("## HUMAN REVIEW NOTES -- HIGHEST PRIORITY\nA person reviewed the previous "
                     "sample and wrote these notes. Apply every one of them; they override any "
                     "other guidance in this prompt except the hard draw()/kit restrictions:\n"
                     + "\n".join(f"- {x}" for x in feedback))
    if preset:
        parts.append(_preset_text(preset))
    parts.append(f"## Canvas\nW={W} H={H} ({'portrait 9:16' if H > W else 'landscape 16:9'}), "
                 f"{page.FPS} fps.")
    parts.append("## Storyboard (all scenes, in order; beats frames are inside the scene)\n"
                 + _storyboard_text(ctx))
    ft = _facts_text(ctx.facts)
    if ft:
        parts.append("## Research facts (only state numbers from here or common knowledge)\n" + ft)
    notes = []
    if ctx.bg_data_url:
        notes.append(llm.BG_NOTE + "\nstyle.json theme colours (ink, dim, panel fills) must stay "
                     "readable on this background.")
    if ctx.images:
        notes.append(llm.IMG_NOTE.format(sid="<scene id>", place="see the scene's illustration "
                                         "field in the storyboard"))
    if ctx.clips:
        notes.append("Scenes with \"clip\": true: " + llm.CLIP_SCENE_NOTE)
    if ctx.context:
        notes.append(ctx.context)
    if notes:
        parts.append("## Extra notes\n" + "\n\n".join(notes))
    if sample_id:
        parts.append(f"## Sample scene\nKeep the sample scene \"{sample_id}\" unless the human "
                     "notes ask for another one.")
    if stage == "draw" and frozen:
        parts.append("## The design kit (FINAL: do not change it; call it as T.k / T.style)\n"
                     "=== STYLE ===\n" + json.dumps(frozen.get("style") or {}, ensure_ascii=False,
                                                    indent=1)
                     + "\n=== KIT ===\n" + (frozen.get("kit_js") or ""))
    if previous:
        title = ("## The previous version (the one the notes / problems are about)\n"
                 "Change what the notes and problems ask for and keep what works.")
        body = ""
        if stage == "kit":
            body = ("\n=== SAMPLE ===\n" + json.dumps(
                {"scene": previous.get("sample_id"), "reason": previous.get("reason", "")},
                ensure_ascii=False) + "\n=== STYLE ===\n"
                + json.dumps(previous.get("style") or {}, ensure_ascii=False, indent=1)
                + "\n=== KIT ===\n" + (previous.get("kit_js") or ""))
        parts.append(title + body + "\n=== DRAW ===\n" + (previous.get("sample_code") or ""))
    if issues:
        parts.append("## Problems found in the previous version (fix every error; warnings when "
                     "cheap)\n" + "\n".join(
                         f"- [{x['severity']}/{x['kind']}] {x['detail']}"
                         + (f" -> fix: {x['fix']}" if x.get("fix") else "") for x in issues))
    if stage == "kit":
        parts.append(f"This is STEP 1. Return the SAMPLE, STYLE and KIT sections now (kit.js "
                     f"at most {KIT_LINES} lines / {KIT_CHARS} characters).")
    else:
        sid = sample_id or "<sample>"
        parts.append(f"This is STEP 2. Write the draw() of the sample scene \"{sid}\" with the "
                     f"kit above and return only the DRAW section (at most {DRAW_LINES} lines).")
    return "\n\n".join(parts)


# ---- parsing + normalisation ---------------------------------------------------------------

SECTION = re.compile(r"^\s*=+\s*(SAMPLE|STYLE|KIT|DRAW)\s*=+\s*$", re.M)


def _unfence(t: str) -> str:
    t = re.sub(r"^\s*```[a-zA-Z]*\s*\n", "", t.strip())
    return re.sub(r"\n\s*```\s*$", "", t).strip()


def _json_obj(t: str) -> dict:
    t = _unfence(t)
    i, j = t.find("{"), t.rfind("}")
    if i < 0 or j < i:
        raise ValueError("no JSON object")
    return json.loads(t[i: j + 1])


# public names for reuse by other modules (a copy is used by cinematic-3d-site's app.site.design)
unfence = _unfence
json_obj = _json_obj


def _func(t: str, head: str) -> str:
    t = _unfence(t)
    i = t.find(head)
    if i < 0:
        return ""
    t = t[i:]
    return t[: t.rfind("}") + 1]


def parse_sections(text: str, want: tuple = ("SAMPLE", "STYLE", "KIT", "DRAW")) -> dict:
    """Model output -> {sample: {scene, reason}, style: dict, kit_js, sample_code, problems}.
    Missing (among want) or unparsable sections are reported in problems (never raises)."""
    marks = list(SECTION.finditer(text))
    sec = {}
    for k, m in enumerate(marks):
        end = marks[k + 1].start() if k + 1 < len(marks) else len(text)
        sec.setdefault(m.group(1), text[m.end(): end])
    out = {"sample": {}, "style": {}, "kit_js": "", "sample_code": "", "problems": []}
    if want == ("DRAW",) and "DRAW" not in sec and "function draw(" in text:
        sec["DRAW"] = text  # a bare function without the marker line
    for name in want:
        if name not in sec:
            out["problems"].append(f"output has no === {name} === section")
    for name, key in (("SAMPLE", "sample"), ("STYLE", "style")):
        if name in sec:
            try:
                out[key] = _json_obj(sec[name])
            except ValueError as e:
                out["problems"].append(f"{name} section is not valid JSON: {e}")
    if "KIT" in sec:
        out["kit_js"] = _func(sec["KIT"], "function makeKit(") or _unfence(sec["KIT"])
    if "DRAW" in sec:
        out["sample_code"] = _func(sec["DRAW"], "function draw(") or _unfence(sec["DRAW"])
    return out


def _num(v, lo, hi, default, as_int=False):
    try:
        x = float(v)
    except (TypeError, ValueError):
        x = float(default)
    if x != x:  # NaN
        x = float(default)
    x = min(max(x, lo), hi)
    return int(round(x)) if as_int else round(x, 4)


def seed_style(preset: dict | None) -> dict:
    """DEFAULT_STYLE with a preset's theme / type / transition / motion values laid over it
    (same validation and clamps as the model's own values)."""
    base = normalize_style({}) if not preset else normalize_style(
        {k: preset.get(k) for k in ("theme", "type", "transition", "motion")
         if isinstance(preset.get(k), dict)})
    for k in ("motifs", "kit_api", "notes"):
        base[k] = json.loads(json.dumps(DEFAULT_STYLE[k]))
    return base


IDENT = re.compile(r"^[A-Za-z_$][\w$]{0,39}$")


def helper_names(raw) -> list[str]:
    """JS identifiers in a motif helper / kit_api name as models write them: "chip/gpuBlock",
    "a, b", "T.k.bar(ctx, x)" -> ["chip", "gpuBlock"], ["a", "b"], ["bar"]; anything that is
    not an identifier is dropped (the kit probe would look up T.k["a/b"] and fail)."""
    s = re.sub(r"\([^)]*\)?", " ", str(raw or "")).replace("T.k.", " ")
    out = []
    for p in re.split(r"[/,|;\s]+", s):
        if IDENT.match(p) and p not in out:
            out.append(p)
    return out


def normalize_style(raw: dict | None, base: dict | None = None) -> dict:
    """style.json with every key of §7: missing keys get defaults (base, e.g. seed_style of a
    preset, else DEFAULT_STYLE), colours must be hex, type / safe / timing numbers are clamped
    to sane ranges, every required kit function and every motif helper is listed in kit_api.
    Motif helper and kit_api names holding several names ("a/b", "a, b") are split into one
    entry each; parts that are not JS identifiers are dropped."""
    raw = raw if isinstance(raw, dict) else {}
    st = json.loads(json.dumps(base or DEFAULT_STYLE))
    th = raw.get("theme") if isinstance(raw.get("theme"), dict) else {}
    for k in ("bg", "ink", "dim", "accent", "accent2"):
        v = str(th.get(k) or "").strip()
        if HEX.match(v):
            st["theme"][k] = v
    font = str(th.get("font") or "").strip()
    if font and len(font) <= 200:
        if not re.search(r"Noto Sans CJK|PingFang|Source Han|Hiragino|Microsoft YaHei", font):
            font += ', "Noto Sans CJK SC"'
        if not re.search(r"sans-serif|serif|monospace\s*$", font):
            font += ", sans-serif"
        st["theme"]["font"] = font
    for grp, fields in CLAMP.items():
        src = raw.get(grp) if isinstance(raw.get(grp), dict) else {}
        for k, (lo, hi) in fields.items():
            st[grp][k] = _num(src.get(k, st[grp][k]), lo, hi, st[grp][k], (grp, k) in INT_FIELDS)
    for grp in ("transition", "motion"):
        src = raw.get(grp) if isinstance(raw.get(grp), dict) else {}
        for k, v in src.items():
            if k not in CLAMP.get(grp, {}) and isinstance(v, (str, int, float)):
                st[grp][k] = str(v)[:200] if isinstance(v, str) else v
    st["motifs"], seen_m = [], set()
    for m in raw.get("motifs") or []:
        if not isinstance(m, dict) or not m.get("helper"):
            continue
        names = helper_names(m["helper"])
        for h in names:
            if h not in seen_m:
                seen_m.add(h)
                name = str(m.get("name") or h)[:40] if len(names) == 1 else h
                st["motifs"].append({"name": name, "helper": h,
                                     "desc": str(m.get("desc", ""))[:200]})
    api, seen = [], set()
    for a in raw.get("kit_api") or []:
        if not isinstance(a, dict) or not a.get("name"):
            continue
        for name in helper_names(a["name"]):
            if name not in seen:
                seen.add(name)
                api.append({"name": name, "sig": str(a.get("sig", ""))[:200],
                            "desc": str(a.get("desc", ""))[:300]})
    for a in REQUIRED_API:
        if a["name"] not in seen:
            seen.add(a["name"])
            api.append(dict(a))
    for m in st["motifs"]:
        if m["helper"] not in seen:
            seen.add(m["helper"])
            api.append({"name": m["helper"], "sig": f"{m['helper']}(ctx, x, y, size, opts)",
                        "desc": m["desc"]})
    st["kit_api"] = api
    st["notes"] = str(raw.get("notes") or "")[:2000]
    return st


# ---- checks --------------------------------------------------------------------------------

PROBE_ID = "__kit_probe__"
PROBE_WORD = "探针"
PROBE_TEXT = "Prefill 阶段一次并行处理整段提示词，Decode 阶段每步只生成一个 token"
PROBE_DRAW = r"""function draw(ctx, f, n, W, H, T) {
  const k = T.k || {};
  const need = __NEED__;
  const miss = need.filter((x) => typeof k[x] !== 'function');
  if (miss.length) throw new Error('kit is missing functions: ' + miss.join(', '));
  const bad = [];
  const num = (v) => typeof v === 'number' && isFinite(v);
  const near = (a, b, e) => num(a) && Math.abs(a - b) <= e;
  const rect = (r) => r && num(r.x) && num(r.y) && num(r.w) && num(r.h) && r.w > 0 && r.h > 0;
  const st = T.style || {};
  const lead = ((st.motion || {}).beat_lead_frames) || 0;
  const tin = ((st.transition || {}).in_frames) || 12;
  const cb = ((st.safe || {}).caption_bottom) || 0.16;
  const check = (name, fn) => {
    ctx.save();
    try { const r = fn(); if (r !== true) bad.push(name + (typeof r === 'string' ? ': ' + r : '')); }
    catch (e) { bad.push(name + ' threw: ' + String(e && e.message || e)); }
    ctx.restore();
  };
  check('ease(0)=0 and ease(1)=1', () => near(k.ease(0), 0, 1e-3) && near(k.ease(1), 1, 1e-3));
  check('reveal(f, at, dur) goes 0 -> 1', () => near(k.reveal(0, 10, 20), 0, 1e-3)
    && near(k.reveal(40, 10, 20), 1, 1e-3) && num(k.reveal(20, 10, 20)));
  check('enter(0)~0, enter(in_frames+2)=1', () => near(k.enter(0), 0, 0.15) && near(k.enter(tin + 2), 1, 1e-3));
  check('exit(0, n)=1, exit(n-1, n)~0', () => near(k.exit(0, 120), 1, 1e-3) && num(k.exit(119, 120)) && k.exit(119, 120) < 0.2);
  check('rand(seed) is a seeded PRNG in [0, 1)', () => { const a = k.rand(7), b = k.rand(7);
    const x = a(), y = a(); return num(x) && x >= 0 && x < 1 && x === b() && x !== y; });
  check('beat(word) reads T.sceneBeats', () => k.beat(__WORD__) === 30 && k.beat('不存在的词') === null);
  check('beatAt(word, fallback)', () => k.beatAt(__WORD__, 99) === 30 - lead && k.beatAt('不存在的词', 99) === 99);
  check('font(kind) returns a css font', () => /px/.test(String(k.font('label'))) && /px/.test(String(k.font('title', 700))));
  check('safe(ctx) box above the caption zone', () => { const s = k.safe(ctx);
    return s && num(s.x0) && num(s.y0) && num(s.x1) && num(s.y1) && s.x1 > s.x0 && s.y1 > s.y0
      && s.y1 <= H * (1 - cb) + 1 || 'got ' + JSON.stringify(s); });
  check('wrap(ctx, text, maxW) wraps within maxW and keeps every character', () => {
    ctx.font = k.font('label'); const mw = W * 0.18;
    const lines = k.wrap(ctx, __TEXT__, mw);
    if (!Array.isArray(lines) || lines.length < 2) return 'expected several lines, got ' + JSON.stringify(lines);
    const wide = lines.filter((l) => ctx.measureText(l).width > mw + 2);
    if (wide.length) return 'lines wider than maxW: ' + JSON.stringify(wide);
    return lines.join('').replace(/\s/g, '') === __TEXT__.replace(/\s/g, '') || 'characters lost';
  });
  check('panel(ctx, text, x, y, {maxW}) returns a rect within maxW', () => {
    const mw = W * 0.25; const r = k.panel(ctx, __TEXT__, W * 0.1, H * 0.2, {maxW: mw});
    return rect(r) && r.w <= mw + 2 || 'got ' + JSON.stringify(r); });
  check('title(ctx, text, opts) returns a rect', () => rect(k.title(ctx, '标题 Title', {f: 30})) || 'no rect');
  check('label(ctx, text, x, y, opts) returns a rect', () => rect(k.label(ctx, '标签', W * 0.5, H * 0.5, {})) || 'no rect');
  check('arrow(ctx, x1, y1, x2, y2, opts)', () => { k.arrow(ctx, 10, 10, 200, 80, {t: 0.5}); return true; });
  for (const name of __EXTRA__) {
    check(name + '(ctx, x, y, size, opts) draws without throwing', () => {
      k[name](ctx, W * 0.5, H * 0.4, H * 0.1, {t: 0.5, alpha: 1}); return true; });
  }
  if (bad.length) throw new Error('kit behaviour: ' + bad.join(' | '));
}"""


def probe_kit(d: Path, kit_js: str, style: dict, width: int, height: int) -> list[str]:
    """Render a probe page whose draw() checks that every required kit function, every kit_api
    name and every motif helper exists on T.k and that the required ones behave (ease, reveal,
    enter/exit, seeded rand, beat/beatAt, wrap, safe, panel ...). Returns problems ([] = ok)."""
    names = list(dict.fromkeys(REQUIRED + [a["name"] for a in style.get("kit_api") or []]
                               + [m["helper"] for m in style.get("motifs") or []]))
    motifs = [m["helper"] for m in style.get("motifs") or []]
    code = (PROBE_DRAW.replace("__NEED__", json.dumps(names, ensure_ascii=False))
            .replace("__EXTRA__", json.dumps(motifs, ensure_ascii=False))
            .replace("__WORD__", json.dumps(PROBE_WORD, ensure_ascii=False))
            .replace("__TEXT__", json.dumps(PROBE_TEXT, ensure_ascii=False)))
    beats = [{"scene": PROBE_ID, "word": PROBE_WORD, "cue": "", "frame": 30}]
    html = page.build_page([{"id": PROBE_ID, "title": "probe"}], [120], {PROBE_ID: code},
                           width, height, kit_js=kit_js, style=style, beats=beats)
    p = page.write_page(d, html)
    try:
        _, errors = page.render_stills(p, [30], Path(d) / "stills" / "design_probe", width,
                                       height, prefix="probe")
    except RuntimeError as e:
        return [f"kit.js does not load: {e}"[:600]]
    finally:
        p.unlink(missing_ok=True)
    return [str(e.get("error"))[:1200] for e in errors]


NAMES_DRAW = """function draw(ctx, f, n, W, H, T) {
  throw new Error('KITNAMES:' + JSON.stringify(Object.keys(T.k || {}).filter((x) => typeof T.k[x] === 'function')));
}"""


def kit_names(d: Path, kit_js: str, style: dict) -> list[str]:
    """Function names T.k has at runtime (Object.keys of the kit, read by a probe page whose
    draw() throws them). Raises RuntimeError when the kit does not load."""
    Path(d).mkdir(parents=True, exist_ok=True)
    html = page.build_page([{"id": "names", "title": "n"}], [10], {"names": NAMES_DRAW}, 320, 180,
                           kit_js=kit_js, style=style)
    p = page.write_page(d, html)
    try:
        _, errors = page.render_stills(p, [2], Path(d) / "stills" / "kit_names", 320, 180,
                                       prefix="names")
    finally:
        p.unlink(missing_ok=True)
    for e in errors:
        m = re.search(r"KITNAMES:(\[.*\])", str(e.get("error")))
        if m:
            return json.loads(m.group(1))
    raise RuntimeError("kit names probe failed: " + json.dumps(errors, ensure_ascii=False)[:400])


def still_frames(n: int, beats: list[dict]) -> list[int]:
    """Scene frames of the sample stills: p = 0.1 .. 0.95 plus each beat frame + 8."""
    fr = [min(n - 1, int(round(p * (n - 1)))) for p in STILL_P]
    fr += [min(n - 1, int(b["frame"]) + BEAT_AFTER) for b in beats[:MAX_BEAT_STILLS]]
    return sorted(set(max(0, x) for x in fr))


REVIEW_SYSTEM = """You review the DESIGN SAMPLE of a narrated explainer video: stills of one
scene in time order (each image is labelled with its scene frame and progress p). The other
scenes will be written later by copying this scene's look and its drawing kit, so defects here
spread to the whole video. You get the scene's narration, visual description, beats (a word of
the narration, what must appear at it, and its frame), the style contract and the frame size
(the stills are downscaled to a long side of 960 px).

Check every still for CONCRETE, VISIBLE defects:
- clipped: text, panel or key shape cut by a frame edge or by its own panel border.
- overlap: text over other text, lines, arrows or shapes so that glyphs are hidden or crossed;
  panels colliding.
- unreadable / too_small: text with poor contrast against what is behind it, or glyphs under
  2.2% of frame height (12 px in a 960x540 still).
- caption_zone: any text or key drawing in the bottom 15% of the frame (reserved for captions).
- empty: a large drawn panel with nothing in it, or more than a third of the frame unused while
  the rest is crowded, in a settled still (p >= 0.5).
- wrong_content: a still that does not show what the narration / visual describe, wrong labels,
  invented numbers, garbled characters (tofu boxes) .
- beat_missed: a beat still (labelled "after beat") where the beat's cue is not visible yet.
- static: two settled stills that look identical although the narration moves on.
- style: the look is not a clean, coherent keynote style (more than two accent colours, clashing
  sizes, inconsistent panel styles) -- only when clearly visible.
Text must be fully visible from p = 0.6 on. The first still (p = 0.1) may still be entering
(fading/rising): half-transparent elements there are fine. The last still (p = 0.95) may be
fading out.

severity: "error" for clipped, overlap, caption_zone, unreadable/too_small text, wrong_content,
a missed beat, garbled text; "warn" for empty, static, style and small things.
Return ONLY JSON, no prose, no code fence:
{"issues": [{"severity": "error|warn", "kind": "clipped|overlap|empty|unreadable|too_small|caption_zone|wrong_content|beat_missed|static|style|other",
  "detail": "which still (frame) and which element, what is wrong",
  "fix": "a concrete change (move/shrink/wrap/recolour, sizes relative to the frame)"}],
 "summary": "one sentence on the overall look"}
When the stills look fine return {"issues": [], "summary": "..."}."""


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
        kind = str(it.get("kind", "other")).strip()
        sev = str(it.get("severity", "warn")).strip().lower()
        out.append({"severity": "error" if sev == "error" else "warn",
                    "kind": kind if kind in ISSUE_KINDS else "other",
                    "detail": str(it.get("detail") or it.get("where") or "")[:700],
                    "fix": str(it.get("fix", ""))[:500]})
    return out, str(obj.get("summary", ""))[:400]


def review_user(scene: dict, n: int, beats: list[dict], style: dict, labels: list[str],
                width: int, height: int, previous: list | None = None) -> str:
    brief = {k: scene.get(k) for k in ("id", "title", "narration", "visual")}
    brief["frames"] = n
    brief["beats"] = beats
    st = {k: style.get(k) for k in ("theme", "type", "safe", "transition", "motion", "notes")}
    text = (f"Frame {width}x{height}. Images in order: " + "; ".join(
        f"image {i + 1} = {x}" for i, x in enumerate(labels))
        + f"\n\nScene:\n{json.dumps(brief, ensure_ascii=False, indent=1)}"
        + f"\n\nStyle contract:\n{json.dumps(st, ensure_ascii=False)}")
    if previous:
        text += ("\n\nThis is a REWRITE. The previous version had these errors; check the same "
                 "places again and report any that remain:\n"
                 + "\n".join(f"- [{x['kind']}] {x['detail']}" for x in previous))
    return text


def _ctx_frames(ctx, sid: str) -> int:
    if hasattr(ctx, "frames_of"):
        return int(ctx.frames_of(sid))
    return int(ctx.frames[[s["id"] for s in ctx.scenes].index(sid)])


def _fallback_sample(ctx) -> str:
    """The most information-dense middle scene by beats, narration and visual length."""
    scenes = ctx.scenes
    pool = scenes[1:-1] if len(scenes) > 2 else scenes
    bb = page.beats_by_scene(ctx.beats)
    return max(pool, key=lambda s: (len(bb.get(s["id"], s.get("beats") or [])),
                                    len(s.get("narration", "")) + len(s.get("visual", ""))))["id"]


def _evaluate(ctx, rnd: dict, sid: str, stills_dir: Path, previous_errors: list | None,
              log) -> dict:
    """Run the static checks, the kit probe, the stills and the vision review of one round.
    Fills rnd['issues'], rnd['stills'] (paths), rnd['labels']; returns rnd."""
    issues = [{"severity": "error", "kind": "code", "detail": p, "fix": ""}
              for p in rnd["problems"]]
    kit, code, style = rnd["kit_js"], rnd["sample_code"], rnd["style"]
    if "kit_issues" not in rnd:
        rnd["kit_issues"] = kit_checks(ctx, kit, style)
    issues += rnd["kit_issues"]
    if not code and not issues:
        issues.append({"severity": "error", "kind": "code", "detail": "no sample draw()",
                       "fix": ""})
    issues += [{"severity": "error", "kind": "code", "detail": f"sample draw(): {p}", "fix": ""}
               for p in (page.check_js(code, "draw") if code else [])]
    if code and not re.search(r"\bT\.k\b", code):
        issues.append({"severity": "error", "kind": "kit", "detail": "the sample draw() does not "
                       "use the kit (T.k)", "fix": "draw text, panels, arrows, timing and motifs "
                       "with T.k helpers"})
    rnd["stills"], rnd["labels"] = [], []
    if issues:  # cannot render broken code
        rnd["issues"], rnd["code_ok"] = issues, False
        return rnd
    n = _ctx_frames(ctx, sid)
    sbeats = page.beats_by_scene(ctx.beats).get(sid, [])
    frames = still_frames(n, sbeats)
    ctx.style, ctx.kit_js = style, kit
    p = ctx.page([sid], {sid: code})
    try:
        paths, errors = page.render_stills(p, frames, stills_dir, ctx.width, ctx.height,
                                           prefix="sample")
    except RuntimeError as e:
        issues.append({"severity": "error", "kind": "code", "detail": str(e)[:600], "fix": ""})
        rnd["issues"], rnd["code_ok"] = issues, False
        return rnd
    finally:
        Path(p).unlink(missing_ok=True)
    seen = set()
    for e in errors:
        msg = str(e.get("error"))[:600]
        if msg not in seen:
            seen.add(msg)
            issues.append({"severity": "error", "kind": "code",
                           "detail": f"draw() threw at scene frame {e.get('f')}: {msg}", "fix": ""})
    rnd["code_ok"] = not any(x["kind"] in ("code", "kit") for x in issues)
    beat_after = {min(n - 1, b["frame"] + BEAT_AFTER): b["word"] for b in sbeats}
    labels = [f"frame {fr} (p={fr / max(1, n - 1):.2f})"
              + (f", after beat “{beat_after[fr]}”" if fr in beat_after else "") for fr in frames]
    rnd["stills"], rnd["labels"], rnd["frames"] = paths, labels, frames
    if rnd["code_ok"]:
        scene = next(s for s in ctx.scenes if s["id"] == sid)
        t = time.monotonic()
        try:
            text = llm.ask_images(REVIEW_SYSTEM, review_user(
                scene, n, sbeats, style, labels, ctx.width, ctx.height, previous_errors),
                [x.read_bytes() for x in paths], max_tokens=3000)
            vis, rnd["summary"] = parse_issues(text)
            issues += vis
        except Exception as e:  # noqa: BLE001 - an unreadable review never blocks the design
            rnd["summary"] = ""
            if log:
                log(f"design: vision review failed ({e})"[:300])
        rnd["review_s"] = time.monotonic() - t
    rnd["issues"] = issues
    return rnd


def _score(rnd: dict) -> tuple:
    errs = sum(1 for x in rnd["issues"] if x["severity"] == "error")
    warns = len(rnd["issues"]) - errs
    return (0 if rnd.get("code_ok") else 1, errs, warns)


def _previous_design(dd: Path) -> dict | None:
    """The design files of an earlier run (what a human revise note is about), or None."""
    try:
        sample = json.loads((dd / "sample.json").read_text())
        sid = sample["scene"]
        return {"sample_id": sid, "reason": sample.get("reason", ""),
                "style": json.loads((dd / "style.json").read_text()),
                "kit_js": unmerge_extras((dd / "kit.js").read_text()),
                "sample_code": (dd.parent / "scenes_code" / f"{sid}.js").read_text(),
                "feedback": sample.get("feedback") or []}
    except (OSError, ValueError, KeyError):
        return None


def _ask(system: str, user: str, what: str, log) -> str:
    """llm.ask with one retry when the reply hits max_tokens: the retry asks for a much
    shorter answer (TERSE). A second cut-off raises."""
    try:
        return llm.ask(system, user, max_tokens=STEP_TOKENS)
    except ValueError as e:
        if "cut off" not in str(e):
            raise
        got = len(getattr(e, "text", "") or "")
        log(f"design: {what} cut off at {STEP_TOKENS} tokens ({got} chars); retrying shorter")
    return llm.ask(system, user + TERSE, max_tokens=STEP_TOKENS)




def _kit_broken(rnd: dict) -> bool:
    """True when a round's errors point at style/kit (rewrite STEP 1), not only at draw()."""
    return any(x["severity"] == "error" and (x["kind"] == "kit" or "kit.js" in x["detail"])
               and not x["detail"].startswith("the sample draw()") for x in rnd["issues"])


def kit_checks(ctx, kit_js: str, style: dict) -> list[dict]:
    """Errors of a kit as issues (kind 'kit'): page.check_js(kind='kit'), then, only when it
    passes, the probe page (probe_kit). [] = the kit loads and behaves."""
    if not kit_js:
        return [{"severity": "error", "kind": "kit", "detail": "kit.js: no function makeKit(T)",
                 "fix": ""}]
    bad = [{"severity": "error", "kind": "kit", "detail": f"kit.js: {p}", "fix": ""}
           for p in page.check_js(kit_js, "kit")]
    if bad:
        return bad
    return [{"severity": "error", "kind": "kit", "detail": p,
             "fix": "make the kit function exist and behave as its signature says"}
            for p in probe_kit(ctx.d, kit_js, style, ctx.width, ctx.height)]


def _kit_step(ctx, system: str, *, notes, previous, issues, sid, preset, base, log,
              tag: str, tm: dict) -> dict:
    """One STEP 1 call (SAMPLE + STYLE + KIT) and its checks: style through finish_style, the
    preset's kit_extras merged into kit.js, rnd['kit_issues'] = parse problems of STYLE / KIT +
    kit_checks. A missing SAMPLE section is only logged (the sample falls back)."""
    log(f"design: {tag} -> Opus (style + kit)")
    t = time.monotonic()
    text = _ask(system, design_user(ctx, notes, previous, issues, sid, stage="kit",
                                    preset=preset), "step 1", log)
    tm["kit"] = tm.get("kit", 0.0) + time.monotonic() - t
    rnd = parse_sections(text, ("SAMPLE", "STYLE", "KIT"))
    rnd["style"] = finish_style(rnd["style"], base, preset)
    rnd["model_kit_js"] = rnd["kit_js"]
    rnd["kit_js"] = merge_extras(rnd["kit_js"], preset)
    t = time.monotonic()
    ki = [{"severity": "error", "kind": "kit", "detail": p, "fix": ""}
          for p in rnd["problems"] if "SAMPLE" not in p]
    for p in rnd["problems"]:
        if "SAMPLE" in p:
            log(f"design: {p}")
    if rnd["kit_js"] and not page.check_js(rnd["kit_js"], "kit"):
        try:  # drop motif / kit_api names the kit does not return (Object.keys(T.k))
            names = kit_names(Path(ctx.d), rnd["kit_js"], rnd["style"])
            rnd["style"] = finish_style(rnd["style"], None, preset, names)
        except RuntimeError as e:
            log(f"design: kit names probe failed ({e})"[:300])
    if rnd["kit_js"] or not ki:
        ki += kit_checks(ctx, rnd["kit_js"], rnd["style"])
    rnd["kit_issues"], rnd["problems"] = ki, []
    tm["kit_check"] = tm.get("kit_check", 0.0) + time.monotonic() - t
    return rnd


def _make_kit(ctx, preset: dict | None, log, *, notes=None, previous=None, issues=None,
              sid: str = "", attempts: int = MAX_ROUNDS, tm: dict | None = None) -> dict:
    """STEP 1 with up to `attempts` calls: a kit that fails check_js or the probe is rewritten
    with its problems (each call also retries once shorter when cut off). Returns the last
    attempt's round dict (kit_issues [] = usable)."""
    system = design_system()
    base = seed_style(preset) if preset else None
    tm = {} if tm is None else tm
    rnd, a = None, 0
    for a in range(1, attempts + 1):
        if rnd is not None:
            previous = {"sample_id": sid or str(rnd["sample"].get("scene") or ""),
                        "reason": str(rnd["sample"].get("reason") or ""), "style": rnd["style"],
                        "kit_js": rnd["model_kit_js"],
                        "sample_code": (previous or {}).get("sample_code") or ""}
            issues = rnd["kit_issues"]
        rnd = _kit_step(ctx, system, notes=notes, previous=previous, issues=issues, sid=sid,
                        preset=preset, base=base, log=log, tag=f"kit attempt {a}", tm=tm)
        if not rnd["kit_issues"]:
            break
        log(f"design: kit attempt {a}: {len(rnd['kit_issues'])} problems")
    rnd["kit_attempts"] = a
    return rnd


def make_kit(ctx: "WorkContext", preset: dict | None, log=None) -> tuple[dict, str]:
    """Only the kit stage: style.json + kit.js for the storyboard in ctx (a fixed one when
    building the preset cache), with check_js + probe and one rewrite on problems, cut-off
    retries included; the preset's kit_extras merged into kit.js by code, style["preset"] =
    its id. No sample draw(). Writes nothing but scratch probe pages/stills under ctx.d.
    Returns (style, kit_js); raises ValueError when no attempt produced a usable kit."""
    log = log or (lambda m: None)
    Path(ctx.d).mkdir(parents=True, exist_ok=True)
    rnd = _make_kit(ctx, preset, log)
    if rnd["kit_issues"]:
        raise ValueError("kit failed: " + "; ".join(x["detail"] for x in rnd["kit_issues"])[:800])
    return rnd["style"], rnd["kit_js"]


def make_design(ctx: "WorkContext", log=None, feedback: list[str] | None = None,
                preset: dict | None = None,
                cached: tuple[dict, str] | None = None) -> Design:
    """Pick the sample scene and write style.json + kit.js + its draw() (≤2 rounds; the round
    with fewer errors is kept; a first round with no error ends it). Round 1 gets its kit from
    `cached` = (style, kit_js) of the preset cache when given (no Opus call: only the probe),
    else from STEP 1 (make_kit's stage: style.json + kit.js + the sample pick, rewritten once
    when check_js / the probe fail); then STEP 2 writes the sample draw() against the frozen
    kit. A rewrite round redoes STEP 1 only when the kit was at fault, else only STEP 2.
    With human feedback the cache is not used: the notes may be about the look, so STEP 1
    rewrites the previous version. preset goes into the prompt below the human feedback,
    seeds style.json and its kit_extras are merged into kit.js by code.
    Writes design/style.json, design/kit.js, design/sample.json (with per-stage timings),
    design/sample_<frame>.png, design/sample_sheet.jpg, scenes_code/<sample_id>.js; sets
    ctx.style / ctx.kit_js. Raises ValueError when no round produced a loadable kit and a
    draw() that runs."""
    log = log or (lambda m: None)
    t_all = time.monotonic()
    d = Path(ctx.d)
    dd = d / "design"
    dd.mkdir(parents=True, exist_ok=True)
    ids = [s["id"] for s in ctx.scenes]
    prev = _previous_design(dd) if feedback else None
    notes = list(dict.fromkeys([str(x).strip()[:2000] for x in
                                ((prev or {}).get("feedback") or []) + list(feedback or [])
                                if str(x).strip()]))
    use_cache = bool(cached and cached[1]) and not notes
    if cached and not use_cache:
        log("design: human notes given: rewriting the kit instead of using the cached one")
    system = design_system()
    rounds: list[dict] = []
    timings: dict = {}
    sid = (prev or {}).get("sample_id") if (prev or {}).get("sample_id") in ids else ""
    reason = ""
    for k in range(1, MAX_ROUNDS + 1):
        tm: dict = {}
        last = rounds[-1] if rounds else None
        if last:
            previous = {"sample_id": sid, "reason": reason, "style": last["style"],
                        "kit_js": unmerge_extras(last["kit_js"]),
                        "sample_code": last["sample_code"]}
            issues = last["issues"]
        else:
            previous, issues = prev, None
        if last is None and use_cache:
            t = time.monotonic()
            st = finish_style(cached[0], None, preset)
            if not preset and (cached[0] or {}).get("preset"):
                st["preset"] = str(cached[0]["preset"])
            kit = merge_extras(cached[1], preset)
            rnd = {"sample": {}, "style": st, "kit_js": kit, "sample_code": "", "problems": [],
                   "kit_issues": kit_checks(ctx, kit, st), "kit_rewritten": False}
            tm["kit_check"] = time.monotonic() - t
            log(f"design: round 1 uses the cached style + kit ({st.get('preset') or 'no preset'})")
        elif last is None or _kit_broken(last) or not last["kit_js"]:
            rnd = _make_kit(ctx, preset, log, notes=notes, previous=previous, issues=issues,
                            sid=sid, attempts=MAX_ROUNDS if last is None else 1, tm=tm)
            rnd["kit_rewritten"] = True
        else:  # the kit was fine: keep it, rewrite only the sample draw()
            rnd = {"sample": {}, "style": last["style"], "kit_js": last["kit_js"],
                   "sample_code": "", "problems": [], "kit_issues": [], "kit_rewritten": False}
        if not sid:
            pick = str(rnd["sample"].get("scene") or "")
            sid = pick if pick in ids else _fallback_sample(ctx)
            reason = str(rnd["sample"].get("reason") or "")[:300]
            if pick not in ids:
                if pick:
                    log(f"design: model picked unknown sample {pick!r}; using {sid}")
                reason = reason or "按信息密度自动选择"
        elif not reason:
            reason = str(rnd["sample"].get("reason") or (prev or {}).get("reason") or "")[:300]
        if rnd["kit_js"] and not rnd["kit_issues"]:
            log(f"design: round {k} step 2 -> Opus (sample draw of {sid})")
            t = time.monotonic()
            text = _ask(system, design_user(ctx, notes, previous, issues, sid, stage="draw",
                                            frozen=rnd, preset=preset), "step 2", log)
            tm["draw"] = time.monotonic() - t
            drw = parse_sections(text, ("DRAW",))
            rnd["sample_code"] = drw["sample_code"]
            rnd["problems"] = rnd["problems"] + drw["problems"]
        else:  # no usable kit: _evaluate reports it; a draw() against it would be wasted
            rnd["sample_code"] = (previous or {}).get("sample_code") or ""
        rnd["round"] = k
        prev_errors = [x for x in last["issues"] if x["severity"] == "error"] if last else None
        t = time.monotonic()
        _evaluate(ctx, rnd, sid, d / "stills" / f"design_r{k}", prev_errors, log)
        tm["review"] = rnd.get("review_s", 0.0)
        tm["render"] = time.monotonic() - t - tm["review"]
        timings[f"round{k}"] = {x: round(v, 1) for x, v in tm.items()}
        rounds.append(rnd)
        errs = [x for x in rnd["issues"] if x["severity"] == "error"]
        log(f"design: round {k}: {len(errs)} errors, {len(rnd['issues']) - len(errs)} warnings "
            f"({', '.join(f'{x} {v:.0f}s' for x, v in tm.items())})")
        if not errs:
            break
    best = min(reversed(rounds), key=_score)  # ties -> the later round
    if not best.get("code_ok"):
        raise ValueError("design failed: " + "; ".join(
            x["detail"] for x in best["issues"] if x["kind"] in ("code", "kit"))[:800])
    # write the kept round
    (dd / "style.json").write_text(json.dumps(best["style"], ensure_ascii=False, indent=1))
    (dd / "kit.js").write_text(best["kit_js"])
    (d / "scenes_code").mkdir(exist_ok=True)
    (d / "scenes_code" / f"{sid}.js").write_text(best["sample_code"])
    for old in dd.glob("sample_*"):
        old.unlink()
    for path, fr in zip(best["stills"], best.get("frames", [])):
        shutil.copyfile(path, dd / f"sample_{fr:05d}.png")
    if best["stills"]:
        (dd / "sample_sheet.jpg").write_bytes(page.contact_sheet(
            best["stills"], cols=3, cell_w=640, labels=best["labels"]))
    timings["total"] = round(time.monotonic() - t_all, 1)
    (dd / "sample.json").write_text(json.dumps({
        "scene": sid, "reason": reason, "rounds": len(rounds), "kept_round": best["round"],
        "issues": best["issues"], "summary": best.get("summary", ""), "feedback": notes,
        "history": [{"round": r["round"], "errors": _score(r)[1], "warnings": _score(r)[2],
                     "kit_rewritten": r.get("kit_rewritten", True)} for r in rounds],
        "preset": (preset or {}).get("name"), "cached_kit": use_cache, "timings": timings},
        ensure_ascii=False, indent=1))
    ctx.style, ctx.kit_js = best["style"], best["kit_js"]
    log(f"design: sample {sid}, kept round {best['round']} of {len(rounds)} "
        f"in {timings['total']:.0f}s")
    return Design(style=best["style"], kit_js=best["kit_js"], sample_id=sid,
                  sample_code=best["sample_code"], rounds=len(rounds), issues=best["issues"],
                  timings=timings)


# ---- timing estimates (design runs before Polly) ---------------------------------------------

# skills/explainer-video-pipeline/scripts/narrate.py: each scene = LEAD + voice + TAIL (ms)
LEAD_MS, TAIL_MS = 450, 850
# Seconds of Polly Zhiyu speech per unit, fitted on the 30 scenes of the 2026-12-04 blind eval
# (data-new/jobs/*: scenes.json narration vs durations.json). With pauses a Chinese sentence
# reads at ~4.2 characters/s; latin words at ~2.6 words/s; short all-caps words are spelled.
SPEECH_S = {"cjk": 0.18, "word": 0.385, "letter": 0.26, "digit": 0.25, "pause": 0.45}
_CJK = re.compile(r"[\u3400-\u9fff\uf900-\ufaff]")
_LATIN = re.compile(r"[A-Za-z]+")
_DIGIT = re.compile(r"\d")
_PAUSE = re.compile(r"[，。！？；：、,.!?;:…—]+")


def speech_seconds(text: str) -> float:
    """Estimated Polly speaking time of a narration text (no lead/tail)."""
    t = str(text or "")
    s = len(_CJK.findall(t)) * SPEECH_S["cjk"]
    for w in _LATIN.findall(t):
        s += SPEECH_S["letter"] * len(w) if w.isupper() and len(w) <= 5 else SPEECH_S["word"]
    s += len(_DIGIT.findall(t)) * SPEECH_S["digit"]
    s += len(_PAUSE.findall(t)) * SPEECH_S["pause"]
    return s


def estimate_frames(scenes: list[dict], fps: int = page.FPS) -> list[int]:
    """Frames per scene without waiting for Polly: LEAD + speech_seconds(narration) + TAIL,
    rounded like narrate.scene_frames. Only for the design step's stills; the sample draw()
    times itself with f / n and T.k.beatAt, so real frames need no rewrite."""
    return [max(1, round((LEAD_MS + speech_seconds(s.get("narration", "")) * 1000 + TAIL_MS)
                         / 1000 * fps)) for s in scenes]


def _find(narration: str, word: str) -> int:
    """Character index of word in narration (exact, then ignoring case / spaces / punctuation
    in both), -1 when absent."""
    k = narration.find(word)
    if k >= 0 or not word:
        return k
    keep = [(i, c.lower()) for i, c in enumerate(narration) if not (c.isspace() or _PAUSE.match(c))]
    hay = "".join(c for _, c in keep)
    needle = "".join(c.lower() for c in word if not (c.isspace() or _PAUSE.match(c)))
    j = hay.find(needle) if needle else -1
    return keep[j][0] if j >= 0 else -1


def estimate_beats(scenes: list[dict], frames: list[int], fps: int = page.FPS) -> list[dict]:
    """beats.json rows [{scene, word, cue, frame, t}] estimated from where each beat word sits
    in the narration: frame = lead + (speech time of the text before it / speech time of the
    whole narration) * the scene's voice frames. Same format as storyboard.compute_beats
    (frame inside the scene, clamped to [0, n-1]; t = global seconds); beat words not in the
    narration are dropped."""
    out, start = [], 0
    lead = LEAD_MS / 1000 * fps
    for s, n in zip(scenes, frames):
        n = int(n)
        nar = str(s.get("narration") or "")
        total = speech_seconds(nar)
        voice = max(0.0, n - (LEAD_MS + TAIL_MS) / 1000 * fps)
        for b in s.get("beats") or []:
            word = str(b.get("word") or "")
            k = _find(nar, word)
            if k < 0:
                continue
            frac = speech_seconds(nar[:k]) / total if total > 0 else 0.0
            frame = max(0, min(max(n - 1, 0), round(lead + frac * voice)))
            out.append({"scene": s.get("id"), "word": word, "cue": b.get("cue", ""),
                        "frame": frame, "t": round((start + frame) / fps, 3)})
        start += n
    return out


def estimate_error(est: list[int], real: list[int]) -> dict:
    """How far estimate_frames was from durations.json: per-scene mean / max absolute error in
    frames, mean relative error and both totals (for the pipeline log)."""
    pairs = [(int(a), int(b)) for a, b in zip(est, real)]
    if not pairs:
        return {"scenes": 0, "mae_frames": 0.0, "max_frames": 0, "mean_rel": 0.0,
                "total_est": 0, "total_real": 0}
    errs = [abs(a - b) for a, b in pairs]
    return {"scenes": len(pairs), "mae_frames": round(sum(errs) / len(errs), 1),
            "max_frames": max(errs),
            "mean_rel": round(sum(e / max(1, b) for e, (_, b) in zip(errs, pairs)) / len(pairs), 3),
            "total_est": sum(a for a, _ in pairs), "total_real": sum(b for _, b in pairs)}
