# Canvas 基础版：sub-agent 并行分镜（接口约定）

Branch `feat/canvas-agents`. This file fixes the interfaces between the parallel parts A–F
before any of them is written. Every part owns only its own files (§9). A change to an
interface here goes through the integration branch, not a part branch.

## 1. Flow

```
需求 → research（AgentCore Web Search + Opus 整理事实）
     → storyboard（旁白 + 画面 + 关键词 beats，一次 Opus）
     → narrate（Polly，实测时长 → durations.json）   ┐ illustrate / clips / music_ai
     → captions（Whisper 词级时间 → words.json）     │ 在 storyboard 之后照旧并行启动
     → beats（关键词 → 帧号，beats.json）             ┘
     → design（选代表分镜写样张 + 设计约定 style.json + 共用画法库 kit.js，视觉检查 ≤2 轮）
     → sample_review（可选人工确认：通过 / 带意见重做 design）
     → scene_agents（N 个 sub-agent 并行，每个 2–3 个相邻分镜：写 → 静态检查 → 截图 → 自查 → 改）
     → review（总览图 + 组间交界帧，一次视觉调用；有 error 的组由原 sub-agent 续改 1 轮）
     → sfx → mix → capture（逐帧渲染 index.html）→ compose（FFmpeg + 字幕）
     → evaluate（自动检查项，eval/report.json）
```

The new flow is the default for `renderer="html"`. `EVP_CANVAS_AGENTS=0` (env) keeps the
old `llm.scene_html` path; a job records which flow ran in `job["canvas_agents"]` (bool).
Fixed-scene jobs (`job["fixed_scenes"]`) skip research and storyboard; if the given scenes
have no `beats`, beats are empty and everything else runs.

## 2. Job fields and step keys (part F owns pipeline.py)

New `job.json` fields: `canvas_agents: bool`, `sample_review: bool` (default false, from
`JobIn.sample_review`), `research: {searched, queries, facts, error}` summary counts only,
`eval: {passed, failed: [check names]}`.

Step keys and labels, in order, when `canvas_agents`:

| key | label |
|---|---|
| research | 理解需求 + 联网检索 |
| storyboard | Opus 5.5 写文稿和分镜 |
| illustrate / clips / music_ai | unchanged |
| narrate | Polly 合成旁白 |
| captions | Whisper 词级时间 |
| design | 样张与设计约定 |
| sample_review | 人工确认样张 (only listed when `sample_review`) |
| scene_agents | sub-agent 并行写分镜代码 |
| review | 统一检查 |
| sfx / mix | unchanged |
| capture | 逐帧渲染 |
| compose | FFmpeg 合成 |
| evaluate | 评估测试 |

`captions` always runs in this flow (beats need `words.json`); `compose` burns captions only
when `job["captions"]`. A step may set `s["note"]` (one short Chinese line) as today.

Human gate: at `sample_review` the step status is `"waiting"` and the job status
`"waiting_review"`. The pipeline thread polls `design/decision.json` every 2 s
(`{"action": "approve"|"revise", "note": str, "at": epoch}`). `revise` re-runs design with the
note (design §6 `feedback`), deletes decision.json and waits again; at most 3 revisions, then
the 4th decision must be approve or the job fails with "样张修改次数已达上限". `delete` of a
`waiting_review` job is refused (409) like a running one.

API (part F, `server/app/main.py`):
- `JobIn.sample_review: bool = False`.
- `POST /api/jobs/{id}/sample-review` body `{"action": "approve"|"revise", "note": str (≤2000)}`
  → 409 unless status is `waiting_review`; writes `design/decision.json`; returns `{"ok": true}`.
- `GET /api/jobs/{id}/canvas/{path}`: read-only files under the job's `research/`, `design/`,
  `stills/`, `review/`, `eval/`, `scenes_code/` (path is `<dir>/<file>`, no `..`, file name
  `[A-Za-z0-9_.-]+`); png/jpg as images, json/js/md as text.

## 3. Files in the job dir `d`

| path | writer | format |
|---|---|---|
| `research/facts.json` | A | §5 |
| `scenes.json` | B (via F) | existing scene objects + `beats`, `facts` (§6) |
| `durations.json`, `audio/sNN.mp3`, `narration.wav` | narrate.py | unchanged |
| `words.json` | captions.py | unchanged: `[{scene, text, start, end}]`, global seconds |
| `beats.json` | B `compute_beats` | `[{scene, word, cue, frame, t}]` frame = inside scene |
| `design/style.json` | C | §7 |
| `design/kit.js` | C | `function makeKit(T) { ...; return {name: fn, ...} }` |
| `design/sample.json` | C | `{scene, reason, rounds, issues: [...], feedback: [notes]}` |
| `design/sample_*.png` | C | stills of the sample scene |
| `design/decision.json` | API | §2 |
| `scenes_code/<id>.js` | C (sample), D (others), E-driven revisions via D | one `function draw(ctx, f, n, W, H, T)` |
| `agents/g<k>.json` | D | `{group: [ids], turns, rounds, status, scenes: {id: {status, fallback, problems}}, log: [...]}` |
| `stills/...png` | anyone through `page.render_stills` | scratch |
| `review/global.json` | E | §8.1 |
| `review/sheet.jpg` | E | contact sheet sent to the vision call |
| `index.html` | F | `page.build_page` of all scenes, final codes |
| `eval/report.json`, `eval/report.md` | E | §8.2 |

## 4. Shared core: `server/app/canvas/page.py` (written, frozen)

Already on the branch and tested. Read its docstrings. Summary:

- `build_page(scenes, frames, codes, W, H, *, kit_js, theme, style, beats, bg_data_url, images, clips) -> str`.
  Draws any subset of scenes. `codes[id]` None → title-card fallback. Exposes to `draw()`:
  `T` theme colours + `T.font`, `T.style` (style.json), `T.k` (kit object = `makeKit(T)`),
  `T.sceneBeats` (`[{word, cue, frame}]` of the current scene), `T.scene`, `T.bg_img`,
  `T.img[id]`, `T.clipFrame`.
- `write_page(d, html, name="")` → path (scratch under `d/.pages/` unless named).
- `render_stills(page, frames, out_dir, W, H, prefix) -> (paths, errors)`; `frames` are GLOBAL
  frame numbers of that page (for a subset page, frame 0 is its first scene's frame 0).
  `errors` = `[{scene, frame, f, error}]` from draw() exceptions; a page that does not load
  raises RuntimeError with the JS syntax error.
- `check_js(src, kind="draw"|"kit") -> [problems]` (signature, banned APIs, node --check).
- `contact_sheet(paths, cols, cell_w, labels) -> jpeg bytes`.
- `scene_starts(frames)`, `beats_by_scene(beats)`.

Deterministic randomness: the kit must provide `T.k.rand(seed)` (a seeded PRNG returning a
function) because `Math.random` is banned.

LLM calls go through `app.llm.ask` / `app.llm.ask_images` (text / vision), and the new
`app.llm.converse_tools` (part D adds it to llm.py, §8.0) for the tool-use loop. Model:
`llm.MODEL_ID` (Opus 5.5). Tests never call Bedrock: monkeypatch these functions.

## 5. Part A: research (`canvas/research.py`, `canvas/websearch.py`, `infra/websearch/`)

```python
# websearch.py
def configured() -> bool                     # gateway URL known
def search(query: str, max_results: int = 5, timeout: float = 30) -> list[dict]
    # [{title, url, published, text}] ; raises WebSearchError on transport/auth failure
# research.py
def research(topic: str, brief: str, language: str, log=None, *, max_queries: int = 4) -> dict
    # writes nothing; returns the facts.json object below. Never raises for search failures:
    # it returns searched=False with error set, and facts from the model's own knowledge
    # marked source_url=None.
```

`facts.json`:
```json
{"searched": true, "error": null, "queries": ["..."],
 "summary": "两三句话：这个主题的要点和观众需要的背景",
 "facts": [{"id": "f1", "claim": "一句可核对的事实", "source_url": "https://...",
            "source_title": "...", "published": "2026-..."|null}],
 "audience": "受众和深度的判断", "angle": "建议的讲解角度"}
```
At most 12 facts, ids `f1..fN`. Flow: one Opus call writes ≤`max_queries` queries from
topic+brief → `search` each (in parallel) → one Opus call keeps only claims supported by a
result, cites the url. User-given URLs in the brief are treated as queries too.

Web search: Amazon Bedrock AgentCore Web Search (connector `web-search`) behind an AgentCore
Gateway `evp-websearch-gw` with IAM inbound auth, us-east-1. Endpoint: MCP streamable HTTP at
`<gatewayUrl>` (ends in `/mcp`), JSON-RPC 2.0 `initialize` → `tools/list` → `tools/call`,
signed with SigV4 service `bedrock-agentcore` using the default boto3 credentials
(botocore `SigV4Auth`; no new dependency). The tool result is one text content block holding
JSON `{id, results: [{title, url, publishedDate, text}]}`; knowledge-graph rows have null
title/url. Config: env `EVP_WEBSEARCH_URL`, else `settings` key `websearch_url` if the settings
module has it, else `data/websearch.json` `{"gateway_url": ...}` written by the setup script.
`infra/websearch/setup_gateway.py` is idempotent: role `evp-websearch-gateway-role` (already
created, with InvokeGateway + InvokeWebSearch), gateway `evp-websearch-gw`, target
`web-search-tool`; prints the URL and writes `data/websearch.json`. Cost: $7 / 1000 queries.

## 6. Part B: storyboard + beats (`canvas/storyboard.py`)

```python
def write_storyboard(topic, language, seconds, *, brief="", facts: dict | None = None,
                     illustrations=0, clips=0, music_ai=False, meta: dict | None = None) -> list[dict]
def compute_beats(scenes: list[dict], frames: list[int], words: list[dict], fps=30) -> list[dict]
```

`write_storyboard` returns the same scene objects `llm.storyboard` returns today (id, title,
narration, visual, sfx, optional illustration/clip; reuse `llm.parse_storyboard` and the same
normalisation — import from llm, do not copy) plus:
- `beats`: 1–4 per scene, `[{"word": str, "cue": str}]`; `word` MUST be an exact substring of
  that scene's narration (drop beats that are not); `cue` = what appears/changes on screen at
  that word.
- `facts`: fact ids from facts.json this scene relies on (may be empty).
- `layout_hint`: one of `title|diagram|compare|steps|chart|quote|end` (free text not allowed).
The prompt uses `facts.summary/facts/angle` and tells the model not to state numbers that are
not in facts or common knowledge. `meta["music_style"]` as today.

`compute_beats`: for each beat find the first occurrence of `word` in the scene's words.json
characters (concatenate the scene's `text` with punctuation stripped, match the word with
punctuation stripped); `t` = start of its first character (global s); `frame` = round((t −
scene_start_s) × fps), clamped to [0, n−1]. Beats whose word is not found are dropped (log).

## 7. Part C: design sample (`canvas/design.py`)

```python
@dataclass
class Design:
    style: dict; kit_js: str; sample_id: str; sample_code: str; rounds: int; issues: list
def make_design(ctx: "WorkContext", log=None, feedback: list[str] | None = None) -> Design
    # writes design/style.json, design/kit.js, design/sample.json, design/sample_*.png,
    # scenes_code/<sample_id>.js
```
Steps: pick the sample scene = the most information-dense non-title, non-end scene (Opus
decides from the storyboard in the same call, `reason` recorded) → one Opus call returns
style.json + kit.js + the sample scene's draw() (delimited sections) → `check_js` both →
render 5 stills of the sample (p = 0.1, 0.3, 0.5, 0.75, 0.95 of the scene, plus each beat
frame +8) → one vision call (`ask_images`) returns issues JSON → if any `error` issue, rewrite
with the issues (≤2 rounds total) and keep the round with fewer errors. `feedback` = human
notes from sample_review; they go into the prompt with priority.

`style.json`:
```json
{"theme": {"bg": "#..", "ink": "#..", "dim": "#..", "accent": "#..", "accent2": "#..", "font": "..."},
 "type": {"title": 0.06, "subtitle": 0.042, "label": 0.032, "small": 0.026},
 "safe": {"caption_bottom": 0.16, "margin_x": 0.06, "margin_top": 0.07},
 "transition": {"in_frames": 12, "out_frames": 10, "enter": "fade+rise 24px", "exit": "fade",
                "rule": "每段从空白背景开始，结尾 out_frames 内淡出全部元素"},
 "motion": {"reveal_by": 0.6, "ease": "easeOutCubic", "beat_lead_frames": 4},
 "motifs": [{"name": "gpu", "helper": "gpuIcon", "desc": "什么时候用"}],
 "kit_api": [{"name": "title", "sig": "title(ctx, text, opts)", "desc": "..."}],
 "notes": "其他约定（色彩含义等）"}
```
`type` values are fractions of H. `kit_api` lists every kit function with signature; every
helper named in `motifs` is in `kit_api`. kit.js must include at least: `title`, `panel`
(text in a measured rounded panel), `label`, `arrow`, `ease`, `reveal(f, at, dur)` (0..1),
`beat(word)` (frame of that beat in the current scene, or null — reads `T.sceneBeats`),
`enter(f)` / `exit(f, n)` (alpha per transition rule), `rand(seed)`, `wrap(ctx, text, maxW)`.
When a background image exists (`T.bg_img`), style.json theme must keep text readable on it.

## 8. Parts D and E

### 8.0 WorkContext (part D defines it in `canvas/workers.py`; C and E import it)

```python
@dataclass
class WorkContext:
    d: Path; scenes: list[dict]; frames: list[int]; width: int; height: int
    beats: list[dict]; facts: dict
    style: dict = field(default_factory=dict); kit_js: str = ""
    bg_data_url: str = ""; images: dict = field(default_factory=dict)   # {id: data URL}
    clips: dict = field(default_factory=dict)                           # {id: frame count}
    context: str = ""                                                    # scene_context.txt
    def page(self, ids: list[str], codes: dict) -> Path   # build_page of those scenes → write_page
    def frames_of(self, sid: str) -> int
```

`llm.converse_tools(system, messages, tools, max_tokens=12000) -> dict`: one Bedrock
`converse` (non-stream is fine) with `toolConfig`; returns the assistant message
(`{"role": "assistant", "content": [...]}`) and `stopReason`. Part D adds it to llm.py (only
this function; nothing else in llm.py changes).

### 8.1 Part D: scene sub-agents (`canvas/workers.py`)

```python
def plan_groups(scenes, frames, sample_id: str, size=(2, 3)) -> list[list[int]]
    # contiguous groups of 2-3 scene indexes, balanced by total frames; the sample scene is
    # excluded from groups (its code is already final) unless the review asks to fix it;
    # 1 leftover scene joins its neighbour; a 1-scene video gives one group of 1.
class SceneWorker:
    def __init__(self, ctx: WorkContext, k: int, idx: list[int], sample_code: str, log=None)
    def run(self) -> dict          # {sid: code or None}; writes scenes_code/<sid>.js, agents/g<k>.json
    def revise(self, issues: list[dict]) -> dict   # continues the SAME conversation
def run_workers(ctx, groups, sample_code, log=None, max_parallel=4) -> tuple[dict, list[SceneWorker]]
    # parallel run(); returns ({sid: code or None}, workers) — workers kept for revise()
```
Each worker is a Bedrock tool-use loop (≤14 model turns per run, ≤6 per revise). System
prompt: the draw() contract (signature, banned APIs, bottom safe area, text-by-p=0.6 rule from
today's `llm.SCENE_SYSTEM`), style.json, kit.js source + kit_api, the sample scene's code as
the reference for look and density, the whole storyboard (titles + narration, so it knows
its neighbours), its own scenes in full (narration, visual, beats with frames, facts claims,
frame count, illustration/clip notes as `llm.IMG_NOTE` / `CLIP_SCENE_NOTE`). Rule: animate
each beat's cue so it starts at `T.k.beat(word)` (± beat_lead_frames), use kit helpers
instead of re-drawing motifs, follow the transition rule.

Tools (JSON schema in toolConfig):
- `check_code {scene_id, code}` → `check_js` problems.
- `render_stills {scene_id, code, at: [0..1 floats, ≤6]}` → images (PNG→JPEG long side 960)
  + draw() errors; frames = scene progress → frame inside the scene; the page holds only that
  scene (`ctx.page([sid], {sid: code})`). Max 4 render calls per scene per run.
- `submit {scene_id, code}` → accepted only when `check_js` is clean and one render raised no
  draw() errors; otherwise returns the problems.
The run ends when every scene of the group is submitted or the turn budget is used up; an
unsubmitted scene gets its best checked code, else None (title-card fallback). Exceptions
inside a worker never kill the others.

### 8.2 Part E: global review + evaluate (`canvas/review.py`, `canvas/evaluate.py`)

```python
def global_review(ctx: WorkContext, codes: dict, groups: list[list[int]], log=None) -> dict
    # writes review/sheet.jpg, review/global.json; returns it
def evaluate(job: dict, d: Path, ctx: WorkContext | None = None) -> dict
    # writes eval/report.json + eval/report.md; returns {passed, checks}
```
`global_review`: stills of every scene at p = 0.5 and 0.95, plus the last frame of each
group's last scene and the first 15 frames' end (frame 14) of the next group's first scene →
one contact sheet (labels `sid@p`) → one `ask_images` call with the storyboard and style →
`review/global.json`:
```json
{"issues": [{"scene": "id", "severity": "error|warn",
             "kind": "style_drift|overlap|clipped|empty|unreadable|boundary_jump|wrong_content|caption_zone",
             "detail": "...", "fix": "..."}],
 "summary": "...", "rounds": 1}
```
The pipeline (F) gives each group's `error` issues to that group's worker `revise`, re-runs
`global_review` once on the revised scenes, and keeps per scene the version with fewer errors.
If the sample scene has errors, a one-scene SceneWorker is created for it.

`evaluate` checks (each `{name, ok, value, threshold, detail}`; `passed` = all hard checks ok):
- hard `av_duration`: |video − audio| ≤ 0.1 s (ffprobe `FFPROBE` from pipeline).
- hard `total_frames`: silent.mp4 frames == sum(durations.json).
- hard `no_fallback`: no scene ended as fallback (codes None or draw errors at capture).
- soft `narration_level`: narration_bgm.wav voiced RMS in −30..−14 dBFS (numpy on PCM decoded
  by FFMPEG to s16le; do not rely on volumedetect).
- soft `music_bed`: music-only lead-in RMS between −45 and −20 dBFS when music is not `none`.
- soft `static_frames`: no run of > 3 s with mean abs frame diff < 0.5 (frames sampled at
  6 fps from silent.mp4, 320 px wide grey).
- soft `beat_motion`: for each beat, mean abs diff between frames (beat−6) and (beat+10) of
  that scene region above the caption zone > 1.0; report the share that pass (ok ≥ 70 %).
- soft `captions`: when captions on, words.json covers ≥ 95 % of narration characters.
- info `review_errors_left`: error issues remaining after review.
report.md: a Chinese table of the checks.

## 9. Ownership

| part | files (create/edit only these) | tests |
|---|---|---|
| A research | `server/app/canvas/research.py`, `canvas/websearch.py`, `infra/websearch/*` | `server/tests/test_canvas_research.py` |
| B storyboard | `server/app/canvas/storyboard.py` | `server/tests/test_canvas_storyboard.py` |
| C design | `server/app/canvas/design.py` | `server/tests/test_canvas_design.py` |
| D workers | `server/app/canvas/workers.py`, `llm.py` (only add `converse_tools`) | `server/tests/test_canvas_workers.py` |
| E review/eval | `server/app/canvas/review.py`, `canvas/evaluate.py` | `server/tests/test_canvas_review.py`, `test_canvas_evaluate.py` |
| F wiring + UI | `server/app/pipeline.py`, `server/app/main.py`, `server/app/workflows/nodes.py`, `web/src/pages/Workbench.jsx`, `web/src/pages/JobPage.jsx`, `web/src/styles.css`, `web/src/api.js` | `server/tests/test_canvas_pipeline.py` |
| integration | docs (`README.md`, `docs/CANVAS_AGENTS.md`, `docs/DESIGN.md`), `skills/explainer-video-pipeline/SKILL.md`, fixes across parts | full suite + one real job |

Parts code against the signatures above and stub the others in their tests (monkeypatch).
Part C and E import `WorkContext` from workers.py: until D lands, they define a test-local
stand-in with the same fields. No part changes `page.py`; a needed change is reported in the
part's PR description for the integration step.

Testing rule (AI-DLC): each part commits unit tests with mocked LLM / search / Playwright
where needed, and at least one test that really renders stills through `page.render_stills`
(Chromium is installed in the venv). Run `~/.cache/explainer-video/venv/bin/python -m pytest
-q server/tests/<your tests>` from the repo root, capture the exit code, push only when 0.

## 10. As built (integration, 2026-12-04)

Where the code differs from the sections above, the code and this list win.

- §1/§2 steps: beats are computed inside the `captions` step (no `beats` key). Fixed scenes
  skip research and write an empty `beats.json` when they have no beats. `pipeline.recover()`
  runs in the FastAPI startup hook (never at import) and marks queued / running /
  waiting_review jobs of every renderer failed ("服务重启时…").
- §2 API: also `GET /api/jobs/{id}/canvas` (file list per folder); `agents/` is readable too.
- §3 files: `capture_errors.json` (written by `capture_html.py --errors-out`:
  `[{scene, frame, f, error, count}]`, one row per scene + message), `review/final.json`
  (`issues` of the kept version of each scene, `errors_before`, `errors_left`, `fixed`,
  `warns`, `kept: {sid: original|revised}`), `review/global_1.json` (first review when a second
  one ran), `design/sample_sheet.jpg`, scratch stills under `stills/`.
- §4 page.py: `contact_sheet` labels use a CJK font (`cjk_font_path()` / `label_font()`:
  env `EVP_CJK_FONT`, Noto Sans CJK / WenQuanYi paths, `fc-match :lang=zh`, else PIL default).
- §5 websearch: `settings.store.DEFAULTS["websearch"] = {"websearch_url": ""}` is the second
  lookup step. Up to 3 URLs in the brief are extra queries. A partial search failure keeps
  `searched=true` with `error` set.
- §6 storyboard: the scene normaliser is `llm.normalise_scenes(scenes, illustrations, clips)
  -> [(scene, raw)]`, shared by `llm.storyboard` and `canvas/storyboard.py`. Both public
  functions take an optional `log=`.
- §7 design: `make_design(ctx, log=None, feedback=None, preset=None)`. Each round is two Opus
  calls: STEP 1 SAMPLE + STYLE + KIT (kit.js budget 320 lines / 15000 chars), STEP 2 the sample
  `draw()` against the frozen kit. A rewrite round redoes STEP 1 only when a kit error was
  found. Each call has `max_tokens` 32000; a cut-off is retried once with a much shorter
  budget (`TERSE`), a second cut-off raises. `preset` (theme / type / transition / motion /
  notes …) goes into the prompt below the human notes and seeds style.json (`seed_style`,
  same clamps); `sample.json` records `preset` (its name) and per round `kit_rewritten`.
  Required kit API = §7 list + `beatAt(word, fallback)`, `font(kind, weight)`, `safe(ctx)`;
  `wrap` returns an array of lines (`design.REQUIRED_API`).
- §8.0 `llm.converse_tools(system, messages, tools, max_tokens=12000, cache=True)` also returns
  `usage`; it places cachePoints after the system prompt and on the last user message. A
  reply cut off at `max_tokens` raises `llm.CutOff` (a ValueError; `llm.ask` raises it too,
  with `.text`).
- §8.1 workers: one model turn may use 32000 tokens (`TURN_TOKENS`); a cut-off turn is
  counted, the model is told to send one scene per turn, and the loop goes on (`cutoffs` in
  `agents/g<k>.json`). The prompt lists the kit API from `style.kit_api` (else
  `design.REQUIRED_API`). `submit` without `code` submits the last rendered code. `k` is the
  0-based group index. `revise()` works on a worker that never ran: it starts from
  `scenes_code/<sid>.js` and keeps that code when nothing is resubmitted. `run_workers`
  returns workers in `groups` order.
- §8.2 review/evaluate: sheet labels `sid@0.50`, `sid@0.95`, `sid@end`, `sid@f14`; up to 12
  stills per image. `evaluate` returns `{passed, failed, soft_failed, skipped, checks}`.
  `music_bed` measures the music-only gaps between sentences (narration.wav silent, outside
  the first 1.5 s and the last 3 s), falling back to the 450 ms lead-in. `review_errors_left`
  reads `review/final.json`. `no_fallback` also reads `capture_errors.json`.
