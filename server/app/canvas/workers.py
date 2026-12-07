"""Scene sub-agents (docs/CANVAS_AGENTS_CONTRACT.md §8.0, §8.1).

Each SceneWorker owns 2-3 neighbouring scenes and runs a Bedrock tool-use loop: it writes a
draw() per scene, checks it (check_code), looks at stills of it (render_stills), fixes it and
submits it (submit). The conversation stays on the worker so the global review can send it
issues later (revise) and the model keeps everything it already knows.

WorkContext       -> what every part needs to build pages of the job (C and E import it)
plan_groups(...)  -> contiguous groups of 2-3 scene indexes, balanced by frames
SceneWorker       -> run() / revise(issues); writes scenes_code/<sid>.js, agents/g<k>.json
run_workers(...)  -> all groups in parallel; a failing worker never kills the others
"""
from __future__ import annotations

import json
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

from . import page as P

RUN_TURNS = 14        # model turns per run()
REVISE_TURNS = 6      # model turns per revise()
RENDERS_PER_SCENE = 4  # render_stills calls per scene per run() / revise()
MAX_AT = 6            # stills per render_stills call
KEEP_IMAGE_RESULTS = 2  # older render results lose their images (keeps the context small)
TURN_TOKENS = 32000   # max_tokens of one model turn (several scenes' code fit)
CUT_NUDGE = ("你上一条回复超过了输出长度上限，整条丢失了（没有任何工具调用被执行）。"
             "请每一轮只给 1 个分镜写代码（一次 render_stills），每个 draw() 控制在 180 行以内，"
             "用 kit 帮手函数代替重复的绘制代码。")
DEFAULT_AT = [0.1, 0.35, 0.6, 0.95]
SUBMIT_CHECK_AT = [0.02, 0.25, 0.5, 0.75, 0.98]


@dataclass
class WorkContext:
    d: Path
    scenes: list[dict]
    frames: list[int]
    width: int
    height: int
    beats: list[dict]
    facts: dict
    style: dict = field(default_factory=dict)
    kit_js: str = ""
    bg_data_url: str = ""
    images: dict = field(default_factory=dict)   # {id: data URL}
    clips: dict = field(default_factory=dict)    # {id: frame count}
    context: str = ""                            # scene_context.txt

    def index(self, sid: str) -> int:
        for i, s in enumerate(self.scenes):
            if s["id"] == sid:
                return i
        raise KeyError(sid)

    def frames_of(self, sid: str) -> int:
        return int(self.frames[self.index(sid)])

    def page(self, ids: list[str], codes: dict) -> Path:
        """build_page of the given scenes (in this order) -> a unique scratch page under
        d/.pages/ (safe to call from several threads)."""
        idx = [self.index(i) for i in ids]
        html = P.build_page([self.scenes[i] for i in idx], [self.frames[i] for i in idx], codes,
                            self.width, self.height, kit_js=self.kit_js, style=self.style,
                            beats=self.beats, bg_data_url=self.bg_data_url,
                            images={k: v for k, v in self.images.items() if k in ids},
                            clips=self.clips)
        return P.write_page(self.d, html)


# ---------------------------------------------------------------- grouping

def plan_groups(scenes: list[dict], frames: list[int], sample_id: str,
                size: tuple = (2, 3)) -> list[list[int]]:
    """Contiguous groups (in the order left after removing the sample scene) of size[0]..size[1]
    scene indexes, chosen to minimise the largest group's frames (then the spread, then prefer
    more groups). 1 remaining scene -> one group of 1; no remaining scene -> []."""
    rest = [i for i, s in enumerate(scenes) if s["id"] != sample_id]
    m = len(rest)
    if m == 0:
        return []
    lo, hi = size
    if m <= hi:
        return [rest]

    def score(gs):
        tot = [sum(frames[i] for i in g) for g in gs]
        return (max(tot), max(tot) - min(tot), -len(gs))

    if m <= 24:  # exhaustive: a few hundred partitions at most
        def every(start):
            if start == m:
                yield []
                return
            for k in range(lo, hi + 1):
                if start + k <= m:
                    for tail in every(start + k):
                        yield [rest[start:start + k]] + tail
        parts = list(every(0))
        if parts:
            return min(parts, key=score)
    # long videos: minimax DP over suffixes (exact for the largest group's frames)
    memo: dict = {}

    def solve(start):
        if start == m:
            return []
        if start not in memo:
            opts = [[rest[start:start + k]] + t for k in range(lo, hi + 1)
                    if start + k <= m and (t := solve(start + k)) is not None]
            memo[start] = min(opts, key=score) if opts else None
        return memo[start]

    return solve(0) or [rest]


# ---------------------------------------------------------------- prompts

WORKER_SYSTEM = """You are a scene sub-agent of an explainer-video renderer. You write the
JavaScript that draws a few neighbouring scenes of one narrated video on a Canvas 2D context,
frame by frame. A headless browser calls draw() for every frame and screenshots it.

## draw() contract
Signature (exactly this name and parameters), one function per scene:
  function draw(ctx, f, n, W, H, T) { ... }
  ctx: CanvasRenderingContext2D, already painted with the background
  f: frame index inside this scene (0 .. n-1); n: frames in this scene; W, H: canvas size
  T: theme {bg, ink, dim, accent, accent2, font} (from style.json), plus
     T.style  = style.json below, T.k = the design kit (kit.js below, already built),
     T.sceneBeats = [{word, cue, frame}] of the current scene, T.scene = scene id,
     T.bg_img / T.img[id] / T.clipFrame only when this prompt says the scene has them.
Hard requirements:
- Draw everything from f alone: no requestAnimationFrame, timers, Date, performance,
  Math.random (use T.k.rand(seed)), window/document/globals, closures over mutable state,
  DOM access, network, eval. Do not create or load images.
- p = f / n is scene progress. Build the diagram up step by step in sync with the narration;
  something must visibly move on every part of the timeline (no static frames).
- Beats: every beat of a scene has a cue (what appears or changes on screen when the narrator
  says that word). Start that cue's animation at T.k.beatAt(word, fallbackFrame) (the beat
  frame minus style.motion.beat_lead_frames, or your fallback when the word has no beat).
- Keep the bottom area (style.safe.caption_bottom of H, default 16%) free of text and key
  drawing: captions go there. T.k.safe(ctx) gives the usable box (y1 is above captions).
- Text timing: every piece of text must be fully visible by p = 0.6 and stay visible until
  the scene's exit transition.
- Text fit: use T.k.panel / T.k.label for text (panel sizes itself from measureText and wraps
  to opts.maxW). T.k.wrap(ctx, text, maxW) returns an ARRAY of lines measured with the current
  ctx.font. Never clip text or let it run past its panel or the canvas.
- Type sizes: T.k.font(kind, weight) with kind title|subtitle|label|small (style.type
  fractions of H); never below the label size for real text.
- Call kit helpers exactly with the signatures in "Kit API" below; a helper that is not listed
  there does not exist.
- Transitions: follow style.transition (each scene starts from the empty background and fades
  everything out in its last out_frames; use T.k.enter(f) / T.k.exit(f, n)).
- Use the kit helpers (title, panel, label, arrow, motifs...) instead of re-drawing them, so
  every scene looks like the same video. Match the reference scene's look and density.
- Only state facts given in the scene brief or common knowledge; no invented numbers.
- Define helper functions INSIDE draw. Keep each function compact (under ~200 lines).

## Tools and workflow
- check_code {scene_id, code}: static check (signature, banned APIs, syntax).
- render_stills {scene_id, code, at}: renders that scene alone at the given progress values
  (0..1, at most 6) and shows you the stills plus any draw() errors. At most 4 renders per
  scene, so make each one count: look hard at overlap, clipping, empty areas, text in the
  caption zone, readability, and whether the cues happen.
- submit {scene_id, code?}: final answer for a scene. Accepted only when the code passes the
  check and renders without draw() errors. Omit code to submit exactly the code of your last
  render_stills call for that scene (saves output).
You may call several tools in one turn, but one reply holds at most about 25000 tokens: send
the full code of at most TWO scenes per turn (each draw() under about 180 lines; use the kit
instead of repeating drawing code). A reply that runs past the limit is lost entirely.
Typical path per scene: write -> render_stills -> fix -> render_stills -> submit (submit
without code reuses your last render). You have a limited number of turns; submit every
scene before they run out.
Reply in tool calls; keep any text short.

## style.json
__STYLE__

## Kit API (T.k.<name>; the functions kit.js defines)
__KIT_API__

## kit.js (T.k = makeKit(T))
```js
__KIT__
```

## Reference scene (already final; match its look, type sizes and density)
Scene id: __SAMPLE_ID__
```js
__SAMPLE__
```

## Whole storyboard (all scenes in order; frames at 30 fps)
__BOARD__
"""

BG_NOTE = """A background image is available as T.bg_img (already loaded, W x H); the page
shell paints it before draw(), so do NOT fill the whole frame with an opaque colour. Put text
on semi-transparent panels and keep it readable on the background."""


def _tools() -> list[dict]:
    code = {"type": "string", "description": "full source of function draw(ctx, f, n, W, H, T)"}
    sid = {"type": "string", "description": "id of one of your scenes"}
    return [
        {"name": "check_code", "description": "Static check of one scene's draw() source. "
         "Returns the list of problems (empty = ok).",
         "inputSchema": {"json": {"type": "object", "properties": {"scene_id": sid, "code": code},
                                  "required": ["scene_id", "code"]}}},
        {"name": "render_stills", "description": "Render one scene alone at the given progress "
         "values and return the stills (JPEG) and the draw() errors. Max 4 calls per scene.",
         "inputSchema": {"json": {"type": "object", "properties": {
             "scene_id": sid, "code": code,
             "at": {"type": "array", "items": {"type": "number", "minimum": 0, "maximum": 1},
                    "maxItems": MAX_AT, "description": "scene progress values 0..1"}},
             "required": ["scene_id", "code"]}}},
        {"name": "submit", "description": "Submit the final code of one scene. Omit code to "
         "submit the code of your last render_stills call for that scene.",
         "inputSchema": {"json": {"type": "object", "properties": {"scene_id": sid, "code": code},
                                  "required": ["scene_id"]}}},
    ]


def _llm():
    from .. import llm
    return llm


# ---------------------------------------------------------------- worker

class SceneWorker:
    # Hooks for reuse (cinematic-3d-site's app.site.workers uses a copy): where final code is written, the word for one unit
    # in nudges, and the tool set of the loop. Defaults keep the Canvas behaviour.
    CODE_DIR = "scenes_code"
    UNIT_WORD = "分镜"
    TURN_TOKENS = TURN_TOKENS
    CUT_NUDGE = CUT_NUDGE

    def tools(self) -> list[dict]:
        return _tools()

    def __init__(self, ctx: WorkContext, k: int, idx: list[int], sample_code: str, log=None):
        self.ctx, self.k, self.idx = ctx, k, list(idx)
        self.ids = [ctx.scenes[i]["id"] for i in self.idx]
        self.sample_code = sample_code or ""
        self._log = log
        self.messages: list = []
        self.system = ""
        self.turns = 0
        self.rounds = 0
        self.tool_calls = 0
        self.cutoffs = 0      # model turns lost to max_tokens
        self.status = "new"
        self.error = None
        self.usage = {"inputTokens": 0, "outputTokens": 0, "cacheReadInputTokens": 0,
                      "cacheWriteInputTokens": 0}
        self.seconds = 0.0
        self.log: list[str] = []
        self.codes: dict = {s: None for s in self.ids}       # current final code per scene
        self.submitted: dict = {}                            # this round's accepted code
        self.best: dict = {}                                 # sid -> (level, code)
        self.last_render: dict = {}                          # sid -> code of last render
        self.clean: set = set()                              # codes rendered without errors
        self.renders: dict = {}
        self.problems: dict = {s: [] for s in self.ids}
        self.scene_status: dict = {s: "pending" for s in self.ids}
        self._pending: list = list(self.ids)                 # scenes this round must submit

    # ---- helpers
    def note(self, msg: str):
        self.log.append(f"t{self.turns}: {msg}"[:300])
        if self._log:
            self._log(f"g{self.k}: {msg}"[:300])

    def _sample_id(self) -> str:
        """Id of the design sample: design/sample.json when present, else '(reference)'."""
        try:
            sid = json.loads((self.ctx.d / "design" / "sample.json").read_text()).get("scene")
            return str(sid) if sid else "(reference)"
        except (OSError, ValueError):
            return "(reference)"

    def _system(self) -> str:
        c = self.ctx
        board = []
        for i, s in enumerate(c.scenes):
            mine = " <- yours" if s["id"] in self.ids else ""
            board.append(f"{i + 1}. [{s['id']}] {s.get('title', '')} ({c.frames[i]} frames){mine}\n"
                         f"   旁白: {s.get('narration', '')}")
        style = dict(c.style or {})
        api = style.pop("kit_api", None) or []
        if not api and c.kit_js:  # no style.json kit_api: the design part's required set
            from .design import REQUIRED_API
            api = REQUIRED_API
        api_lines = "\n".join(f"- {a.get('sig') or a.get('name')}: {a.get('desc', '')}"
                              for a in api if isinstance(a, dict)) or "(no kit)"
        rep = {"__STYLE__": json.dumps(style, ensure_ascii=False, indent=1),
               "__KIT_API__": api_lines,
               "__KIT__": c.kit_js or "function makeKit(T) { return {}; }",
               "__SAMPLE_ID__": self._sample_id(),
               "__SAMPLE__": self.sample_code or "// (no reference scene)",
               "__BOARD__": "\n".join(board)}
        out = WORKER_SYSTEM
        for k in ("__STYLE__", "__KIT_API__", "__SAMPLE_ID__", "__BOARD__"):
            out = out.replace(k, rep[k])
        # code last, so text inside code is never mistaken for a placeholder
        return out.replace("__KIT__", rep["__KIT__"], 1).replace("__SAMPLE__", rep["__SAMPLE__"], 1)

    def _brief(self) -> str:
        from .. import llm
        c = self.ctx
        facts = {f.get("id"): f for f in (c.facts or {}).get("facts") or []}
        parts = [f"Canvas W={c.width} H={c.height}, 30 fps. Your scenes (write one draw() each): "
                 + ", ".join(self.ids)]
        if c.bg_data_url:
            parts.append(BG_NOTE)
        if c.context:
            parts.append("Context every scene needs:\n" + c.context)
        for i in self.idx:
            s = c.scenes[i]
            sid = s["id"]
            n = c.frames[i]
            brief = {k: s.get(k) for k in ("id", "title", "narration", "visual", "layout_hint")
                     if s.get(k)}
            brief["frames"] = n
            brief["seconds"] = round(n / 30, 1)
            brief["position"] = f"scene {i + 1} of {len(c.scenes)}"
            brief["beats"] = [{"word": b["word"], "cue": b.get("cue", ""), "frame": int(b["frame"])}
                              for b in c.beats or [] if b.get("scene") == sid]
            claims = [facts[x]["claim"] for x in s.get("facts") or [] if x in facts]
            if claims:
                brief["facts"] = claims
            txt = f"### Scene {sid}\n" + json.dumps(brief, ensure_ascii=False, indent=1)
            if sid in c.images:
                txt += "\n" + llm.IMG_NOTE.format(
                    sid=sid, place=(s.get("illustration") or {}).get("place", "background"))
            if sid in c.clips:
                txt += "\n" + llm.CLIP_SCENE_NOTE
            parts.append(txt)
        parts.append("Write, render and submit every one of your scenes.")
        return "\n\n".join(parts)

    def _fresh_brief(self) -> str:
        """Brief for a worker whose first call is revise(): the normal brief plus the current
        code of every scene (scenes_code/<sid>.js), which also becomes self.codes."""
        parts = [self._brief().rsplit("\n\n", 1)[0]]
        for sid in self.ids:
            f = self.ctx.d / self.CODE_DIR / f"{sid}.js"
            code = f.read_text() if f.is_file() else ""
            if not self.codes.get(sid) and code:
                self.codes[sid] = code
                self.scene_status[sid] = "accepted"
                self.clean.add(code)
            if code:
                parts.append(f"### Current code of {sid} (already in the video; revise it)\n"
                             f"```js\n{code}\n```")
        parts.append("These scenes already have code. Fix only the review issues below and keep "
                     "everything else as it is.")
        return "\n\n".join(parts)

    def _say(self, text: str):
        """Add a user text; merged into the last user message when that one is last (the
        conversation must alternate roles)."""
        if self.messages and self.messages[-1]["role"] == "user":
            self.messages[-1]["content"].append({"text": text})
        else:
            self.messages.append({"role": "user", "content": [{"text": text}]})

    def _prune_images(self):
        seen = 0
        for m in reversed(self.messages):
            if m["role"] != "user":
                continue
            has = False
            for b in m["content"]:
                tr = b.get("toolResult")
                if not tr:
                    continue
                if any("image" in x for x in tr["content"]):
                    has = True
                    if seen >= KEEP_IMAGE_RESULTS:
                        tr["content"] = [x if "image" not in x else {"text": "(旧截图已省略)"}
                                         for x in tr["content"]]
            if has:
                seen += 1

    def _keep(self, sid, level, code):
        if sid not in self.best or level >= self.best[sid][0]:
            self.best[sid] = (level, code)

    # ---- tools
    def _tool(self, name: str, inp: dict) -> tuple[list, str]:
        """Run one tool call -> (toolResult content blocks, status 'success'|'error')."""
        sid = str(inp.get("scene_id") or "")
        if sid not in self.ids:
            return [{"text": f"unknown scene_id {sid!r}; yours are {self.ids}"}], "error"
        code = inp.get("code")
        if name == "check_code":
            probs = P.check_js(code or "")
            if not probs:
                self._keep(sid, 1, code)
            else:
                self.problems[sid] = probs
            self.note(f"check {sid}: {len(probs)} problems")
            return [{"json": {"ok": not probs, "problems": probs}}], "success"
        if name == "render_stills":
            return self._render(sid, code or "", inp.get("at"))
        if name == "submit":
            return self._submit(sid, code)
        return [{"text": f"unknown tool {name}"}], "error"

    def _render(self, sid, code, at):
        used = self.renders.get(sid, 0)
        if used >= RENDERS_PER_SCENE:
            return [{"text": f"render limit reached for {sid} ({RENDERS_PER_SCENE} per round); "
                             "submit your best code"}], "error"
        probs = P.check_js(code)
        if probs:
            self.problems[sid] = probs
            self.note(f"render {sid}: check failed ({len(probs)})")
            return [{"json": {"ok": False, "problems": probs}}], "error"
        self.renders[sid] = used + 1
        n = self.ctx.frames_of(sid)
        try:
            at = [min(1.0, max(0.0, float(x))) for x in (at or DEFAULT_AT)][:MAX_AT] or DEFAULT_AT
        except (TypeError, ValueError):
            at = DEFAULT_AT
        frames = [min(n - 1, max(0, round(p * (n - 1)))) for p in at]
        paths, errors = self._stills(sid, code, frames, f"{sid}_r{self.renders[sid]}")
        if paths is None:
            self.problems[sid] = [errors]
            self.note(f"render {sid}: page failed")
            return [{"text": "page did not load: " + errors}], "error"
        self.last_render[sid] = code
        if not errors:
            self.clean.add(code)
            self._keep(sid, 2, code)
        else:  # usable as a last resort only: the shell falls back per failing frame
            self._keep(sid, 0.5, code)
            self.problems[sid] = _err_lines(errors)
        from .. import llm
        out = []
        for p, fr, path in zip(at, frames, paths):
            out.append({"text": f"{sid} p={p:.2f} f={fr}/{n}"})
            out.append({"image": {"format": "jpeg",
                                  "source": {"bytes": llm.small_jpeg(path.read_bytes(), 960)}}})
        out.append({"text": "draw() errors: " + (json.dumps(_err_lines(errors), ensure_ascii=False)
                                                 if errors else "none")
                    + f". Renders used for {sid}: {self.renders[sid]}/{RENDERS_PER_SCENE}."})
        self.note(f"render {sid} at={at}: {len(errors)} errors")
        return out, "success"

    def _stills(self, sid, code, frames, prefix):
        """-> (paths, errors) or (None, message) when the page did not load."""
        pg = self.ctx.page([sid], {sid: code})
        try:
            return P.render_stills(pg, frames, self.ctx.d / "stills" / f"g{self.k}",
                                   self.ctx.width, self.ctx.height, prefix=prefix)
        except RuntimeError as e:
            return None, str(e)[:600]
        finally:
            Path(pg).unlink(missing_ok=True)

    def _submit(self, sid, code):
        if not code:
            code = self.last_render.get(sid)
            if not code:
                return [{"text": "no code given and no earlier render of this scene"}], "error"
        probs = P.check_js(code)
        if not probs and code not in self.clean:
            n = self.ctx.frames_of(sid)
            frames = sorted({min(n - 1, max(0, round(p * (n - 1)))) for p in SUBMIT_CHECK_AT})
            paths, errors = self._stills(sid, code, frames, f"{sid}_submit")
            if paths is None:
                probs = [errors]
            elif errors:
                probs = _err_lines(errors)
            else:
                self.clean.add(code)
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

    # ---- loop
    def _loop(self, max_turns: int):
        llm = _llm()
        tools = self.tools()
        used = 0
        while used < max_turns and any(s not in self.submitted for s in self._pending):
            left = max_turns - used
            if left == 2:
                self._say(f"只剩 2 轮。请尽快 submit：{[s for s in self._pending if s not in self.submitted]}")
            self._prune_images()
            try:
                r = llm.converse_tools(self.system, self.messages, tools, max_tokens=self.TURN_TOKENS)
            except ValueError as e:  # reply cut off at max_tokens: lost, ask for smaller turns
                if "cut off" not in str(e):
                    raise
                used += 1
                self.turns += 1
                for k in self.usage:
                    self.usage[k] += int((getattr(e, "usage", None) or {}).get(k) or 0)
                self.cutoffs += 1
                self.note(f"reply cut off at {self.TURN_TOKENS} tokens")
                self._say(self.CUT_NUDGE)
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
                    self._say(f"这些{self.UNIT_WORD}还没有通过 submit：{pend}。请继续用工具完成并 submit。")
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
        """Settle this round's codes, write scenes_code/<sid>.js and agents/g<k>.json."""
        for sid in self._pending:
            if sid in self.submitted:
                self.codes[sid] = self.submitted[sid]
                self.scene_status[sid] = "revised" if revised is not None else "accepted"
            elif revised is not None and self.codes.get(sid):
                self.scene_status[sid] = "unchanged"  # revision not submitted: keep old code
            else:
                lvl, code = self.best.get(sid, (0, None))
                self.codes[sid] = code if lvl > 0 else None
                self.scene_status[sid] = "unsubmitted" if self.codes[sid] else "fallback"
        cd = self.ctx.d / self.CODE_DIR
        cd.mkdir(parents=True, exist_ok=True)
        for sid in self.ids:
            f = cd / f"{sid}.js"
            if self.codes.get(sid):
                f.write_text(self.codes[sid])
            elif self.scene_status.get(sid) == "fallback":
                f.unlink(missing_ok=True)
        self._write_report()
        return dict(self.codes)

    def _write_report(self):
        ad = self.ctx.d / "agents"
        ad.mkdir(parents=True, exist_ok=True)
        rep = {"group": self.ids, "turns": self.turns, "rounds": self.rounds,
               "status": self.status, "error": self.error, "tool_calls": self.tool_calls,
               "cutoffs": self.cutoffs,
               "seconds": round(self.seconds, 1), "usage": self.usage,
               "scenes": {s: {"status": self.scene_status[s], "fallback": not self.codes.get(s),
                              "problems": self.problems.get(s, [])[:8]} for s in self.ids},
               "log": self.log[-120:]}
        (ad / f"g{self.k}.json").write_text(json.dumps(rep, ensure_ascii=False, indent=1))

    def _round(self, max_turns: int, pending: list, revised: set | None):
        self._pending = pending
        self.submitted = {}
        self.renders = {}
        self.rounds += 1
        t0 = time.time()
        try:
            self._loop(max_turns)
            left = [s for s in pending if s not in self.submitted]
            self.status = "done" if not left else "budget"
            if left:
                self.note(f"turn budget used up; not submitted: {left}")
        except Exception as e:  # noqa: BLE001 - keep what was checked so far
            self.status, self.error = "error", str(e)[:500]
            self.note(f"worker error: {e}")
        self.seconds += time.time() - t0
        return self._finish(revised)

    # ---- public
    def run(self) -> dict:
        """First round: write, check, render and submit every scene of the group.
        Returns {sid: code or None}; writes scenes_code/<sid>.js and agents/g<k>.json."""
        self.system = self._system()
        self.messages = [{"role": "user", "content": [{"text": self._brief()}]}]
        return self._round(RUN_TURNS, list(self.ids), None)

    def revise(self, issues: list[dict]) -> dict:
        """Continue the SAME conversation with review issues of this group's scenes; the
        scenes named in issues must be submitted again. Returns {sid: code or None} for the
        whole group (scenes not resubmitted keep their previous code)."""
        mine = [x for x in issues or [] if x.get("scene") in self.ids]
        pending = [s for s in self.ids if any(x.get("scene") == s for x in mine)]
        if not pending:
            return dict(self.codes)
        if not self.system:
            self.system = self._system()
        if not self.messages:
            # A fresh worker (e.g. the pipeline's one-scene worker for the design sample):
            # start from the scenes' current code on disk, so a revision that is never
            # submitted keeps it instead of falling back to the title card.
            self.messages = [{"role": "user", "content": [{"text": self._fresh_brief()}]}]
        lines = [f"- [{x.get('scene')}] {x.get('severity', 'error')} {x.get('kind', '')}: "
                 f"{x.get('detail', '')} -> 建议: {x.get('fix', '')}" for x in mine]
        self._say("统一检查（整片总览图 + 组间交界帧）发现以下问题，请修改这些分镜，"
                  "render_stills 确认后重新 submit：\n" + "\n".join(lines)
                  + f"\n需要重新提交: {pending}")
        self.note(f"revise {pending}: {len(mine)} issues")
        return self._round(REVISE_TURNS, pending, set(pending))


def _err_lines(errors: list[dict]) -> list[str]:
    seen, out = set(), []
    for e in errors:
        key = e.get("error")
        if key in seen:
            continue
        seen.add(key)
        out.append(f"f={e.get('f')}: {key}")
    return out[:8]


def run_workers(ctx: WorkContext, groups: list[list[int]], sample_code: str, log=None,
                max_parallel: int = 4) -> tuple[dict, list[SceneWorker]]:
    """run() every group in parallel (max_parallel at a time). Returns ({sid: code or None},
    workers); a worker that throws marks its scenes fallback, logs, and never raises here."""
    workers = [SceneWorker(ctx, k, g, sample_code, log=log) for k, g in enumerate(groups)]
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

    with ThreadPoolExecutor(max_workers=max(1, min(max_parallel, len(workers)))) as ex:
        results = list(ex.map(one, workers))
    codes: dict = {}
    for r in results:
        codes.update(r)
    if log:
        bad = [s for s, c in codes.items() if not c]
        log(f"sub-agents: {len(codes) - len(bad)}/{len(codes)} 分镜完成"
            + (f"，回退标题卡: {bad}" if bad else ""))
    return codes, workers
