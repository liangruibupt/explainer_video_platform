# Canvas 两种模式：快速 / 精细（接口约定）

Branch `feat/canvas-modes`（从 master 3d6877f 开，已带入画风预置库 `server/app/canvas/presets/`）。
本文件先定各部分之间的接口，再并行实现。每个部分只改 §6 里属于自己的文件。

## 0. 背景

盲评（2026-12-04，5 个题目，`/home/ubuntu/workplace/evp-archive/blind-eval-2026-12-04/results/unblinded.md`）：
Liang 的打分新旧持平（2:2:1，整体 4.6 vs 4.4），AI 评判 5/5 偏向旧流程；新流程平均 14.1 分钟、$3.23，
旧流程 4.7 分钟、$0.63。决定（Liang）：

- 两条流程都保留，作为两种模式：旧流程叫 **快速**（`mode="fast"`），新流程叫 **精细**（`mode="fine"`）。
- 精细模式的设计步骤提速，用三个办法：① 画风预置的 `style.json` + `kit.js` 预先生成并缓存，设计步骤只写样张；
  ② 设计不等配音和字幕，分镜写好就用估计的帧数开始，和配音并行；③ 第一轮没有 error 就不跑第二轮。
- 快速模式在旧流程上加三项：联网检索、关键词帧号、一次统一检查（自动修版面错误）。
- **画风让用户选**，两种模式都能选：12 个预置之一，或「自动」（按主题挑）。

## 1. 任务参数和步骤

`JobIn` 新增（part S，`server/app/main.py`）：
- `mode: "fast" | "fine"`，默认 `"fast"`。只对 `renderer="html"` 有意义；其他渲染方式忽略。
- `style_preset: str`，默认 `"auto"`；取值 `"auto"` 或 `presets.ids()` 里的一个 id；未知 id → 422。
- `sample_review` 只在 `mode="fine"` 生效（fast 模式强制 false）。

环境变量：`EVP_CANVAS_MODE`（未传 `mode` 时的默认值，默认 `fast`）。`EVP_CANVAS_AGENTS=0` 保留为旧开关，
等价于 `EVP_CANVAS_MODE=fast`。`EVP_FAST_EXTRAS=0`：快速模式去掉三项新增（纯旧流程，用于对比）。

`job.json` 新增：`mode`、`style_preset`（用户选的值）、`preset_id`（实际用的 id；auto 解析后的结果）。

快速模式步骤（key / label）：
| key | label |
|---|---|
| research | 理解需求 + 联网检索 |
| storyboard | Opus 5.5 写文稿和分镜 |
| illustrate / clips / music_ai | 不变 |
| narrate | Polly 合成旁白 |
| captions | Polly 词级时间 → 关键词帧号；Whisper 字幕（后台）（集成时改名：关键词帧号来自 Polly speech marks） |
| scene_code | Opus 5.5 写绘制代码（按画风） |
| review | 统一检查 |
| sfx / mix / capture / compose | 不变 |
| evaluate | 评估测试 |

精细模式步骤：和现在一样（research, storyboard, …, narrate, captions, design, [sample_review], scene_agents,
review, sfx, mix, capture, compose, evaluate），但 `design` 在 storyboard 之后就开始，和 narrate / captions 并行
（步骤列表顺序不变，`design` 的 started 可以早于 `narrate` 的 ended）。

## 2. 画风预置资产（part P，`server/app/canvas/presets/`）

每个预置在现有 `<id>.json` 之外新增一个目录 `presets/<id>/`：
- `style.json`：已经过 `design.normalize_style` 的完整 style.json（含 `kit_api`、`motifs`、`theme`、`type`、
  `safe`、`transition`、`motion`、`notes`），带上 `preset` 字段 = id。
- `kit.js`：完整的 `function makeKit(T) {...}`，包含 `design.REQUIRED_API` 里全部函数、该预置 `kit_extras` 的
  helpers 和 motif helpers；通过 `page.check_js(kind="kit")` 和 `design.probe_kit`（或同等的探针）。
- `sample.png`（可选，不提交大图；预览仍用 `previews/<id>.jpg`）。

`presets/__init__.py` 新增（part P）：
```python
def has_kit(pid: str) -> bool
def load_kit(pid: str) -> tuple[dict, str]          # (style, kit_js)；没有缓存时 KeyError
def resolve(style_preset: str, topic: str, scenes: list | None) -> str   # "auto" → pick()；已有
```
资产怎么生成：一个可重复运行的脚本 `server/app/canvas/presets/build_kits.py`（RUN_LIVE 才调 Bedrock），
对每个预置调用一次 design 的 kit 阶段（`design.make_kit(...)`，见 §3），通过检查后写入 `presets/<id>/`。

预览：用缓存的 kit + 一个固定的 4 段分镜，让设计步骤只写样张 draw()，渲染 2×2 预览，替换
`previews/<id>.jpg`（现在 8 个只是色板）。

## 3. 精细模式设计提速（part Q，`server/app/canvas/design.py`）

```python
def make_kit(ctx, preset: dict | None, log=None) -> tuple[dict, str]
    # 只跑 kit 阶段（style.json + kit.js），含检查和截断重试；不写样张。供 build_kits.py 和 make_design 用。
def make_design(ctx, log=None, feedback=None, preset=None, cached: tuple[dict, str] | None = None) -> Design
    # cached=(style, kit_js)：跳过 kit 阶段，直接写样张 draw()；kit 只在样张检查报告 kit 本身的错误时才重写。
    # 第一轮视觉检查没有 error（warn 可以有）就结束，不跑第二轮。
def estimate_frames(scenes: list[dict], fps=30) -> list[int]
    # 不等 Polly：按旁白字数估计（中文约 4.2 字/秒，英文约 2.6 词/秒，加 narrate.py 的 LEAD+TAIL），
    # 和真实 durations.json 的误差记到日志。
def estimate_beats(scenes, frames) -> list[dict]
    # 关键词帧号的估计：按关键词在旁白里的字符位置比例换算，格式同 beats.json。
```
同时修预置联调里发现的三处：`_preset_text` 改用 `presets.design_note(preset)`；`normalize_style` 把
`motifs[].helper` 里含 `/`、`,`、空格的拆开或丢掉；`kit_extras` 不再让模型抄写，由代码合并进 kit.js
（`presets.kit_extras_js(preset)` 拼在 `makeKit` 返回对象里，缺的函数补上，冲突时以预置为准）。

估计帧数只用于设计阶段的截图检查；样张代码必须只靠 `f / n` 和 `T.k.beatAt(word)` 定时，所以换成真实帧数后
不用重写。part Q 要有一个测试证明：同一份样张代码，在估计帧数和真实帧数下各渲染一次都没有 draw() 错误。

## 4. 快速模式（part R，`server/app/canvas/fast.py`）

```python
def write_codes(ctx: WorkContext, log=None, max_parallel=4) -> dict[str, str | None]
    # 每段一次 Opus 调用（和旧的 llm.scene_html 一样并行 4 个），但提示词里给：style.json、kit.js 的 kit_api
    # 列表和源码、这一段的关键词和帧号（T.k.beatAt）、facts 里这一段引用的事实、相邻段标题。返回 {sid: draw 源码}；
    # check_js 不过就带着问题重写一次，再不行 None（标题卡）。写 scenes_code/<sid>.js。
def review_and_fix(ctx, codes: dict, log=None) -> tuple[dict, dict]
    # 调 review.global_review 一次；对有 error 的段，各发一次 Opus 调用（不是工具循环）带着问题重写，
    # 通过 check_js 且渲染一帧无 draw() 错误才替换。不再复查（快速模式只查一次）。返回 (codes, review_summary)，
    # 写 review/final.json（格式同精细模式）。
```
`WorkContext` 用 workers.py 里现有的；`ctx.style`、`ctx.kit_js` 来自预置缓存（`presets.load_kit`）。
预置没有缓存 kit 时（不应该发生），退回现有的 `design.make_kit`。

## 5. 接线和界面（part S）

- `pipeline.py`：两种模式的步骤；精细模式设计与配音并行（storyboard 之后起一个线程：estimate_frames →
  make_design(cached=...)；captions 之后把真实帧数和 beats 写回 ctx，等设计线程结束再进 sample_review /
  scene_agents）；快速模式 scene_code → review → capture；两种模式都按 `preset_id` 载入缓存 kit；
  `evaluate` 两种模式都跑。
- `evaluate.py`：`no_fallback` 在没有 `scenes_code/` 时 skipped，不判失败（盲评发现）。
- `main.py`：`JobIn.mode`、`JobIn.style_preset`；`GET /api/presets` → `list_presets()`；
  `GET /api/presets/{id}/preview` → 预览图（id 校验）。
- `workflows/nodes.py`：explainer.video 节点加 `mode`、`style_preset` 参数。
- 前端：Workbench 在渲染方式为 Canvas 时显示「快速 / 精细」切换（说明一行：快速约 5 分钟、$1；精细约 10 分钟、
  $3，可人工确认样张）和画风选择（带预览缩略图的卡片网格，第一个是「自动」）；「样张需人工确认」只在精细时显示。
  JobPage 显示模式和画风。

## 6. 文件归属

| 部分 | 文件 | 测试 |
|---|---|---|
| P 预置资产 | `server/app/canvas/presets/**`（含新的 `build_kits.py`、`<id>/`、previews）、`docs/CANVAS_PRESETS.md` | `server/tests/test_canvas_presets.py` |
| Q 设计提速 | `server/app/canvas/design.py` | `server/tests/test_canvas_design.py` |
| R 快速模式 | `server/app/canvas/fast.py`（新） | `server/tests/test_canvas_fast.py`（新） |
| S 接线和界面 | `pipeline.py`、`main.py`、`workflows/nodes.py`、`canvas/evaluate.py`、`web/src/**` | `test_canvas_pipeline.py`、`test_canvas_evaluate.py` |
| 集成 | 文档（`docs/CANVAS_AGENTS.md`、`STUDIO.md`、`README.md`、`SKILL.md`、`WORKFLOW.md`）和跨部分修复 | 全套测试 + 真实任务 |

P 需要 Q 的 `make_kit`：P 先写资产格式、`load_kit/has_kit`、`build_kits.py` 和测试；`make_kit` 不在 P 的分支上时，
P 用当前 design.py 的 kit 阶段内部函数或在测试里 monkeypatch，真实生成放到集成步骤做也可以（在报告里写清）。
R、S 用 monkeypatch 代替别的部分。各部分都不改 `page.py`、`workers.py`、`review.py`、`research.py`、`storyboard.py`。
