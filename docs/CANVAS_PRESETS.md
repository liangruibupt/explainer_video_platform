# Canvas 画风预置（style presets）

Canvas 渲染器（`renderer=html`）的设计步骤（`server/app/canvas/design.py` 的 `make_design`）每次都要从零想一套画风：配色、字号、转场、纹理、母题。画风预置把一批验证过的“样子”固化下来：任务说 `style_preset="<id>"`（或 `"auto"`），设计步骤就从这个画风出发，而不是每次重新发明。

预置库在 `server/app/canvas/presets/`：

- `<id>.json`：一个预置，字段见第 3 节。由 `_build.py` 生成（JS 辅助函数写在 Python 源里便于阅读）：`cd server && python -m app.canvas.presets._build`。
- `previews/<id>.jpg`：我们自己生成的预览图（2×2，1280 px 宽，≤150 KB），`previews/runs/<id>.json` 记录它是怎么来的（真实设计步骤 `live` 或静态示意 `static`）、token 数和费用估算。
- `<id>/`：预置的缓存 kit（第 7 节）：`style.json`、`kit.js`，有样张时还有 `sample.js`。由 `build_kits.py` 生成。
- `_hand/`：live kit 阶段做不出来时手写的基础 kit（目前只有 pixel-16bit），`build_kits.py --stage hand` 用它生成 `<id>/`。
- `previews/<id>.jpg`、`previews/runs/<id>.json` 见上一条；`kind: cached-kit` 的记录按阶段（`usage.kits` / `usage.previews`）记 token 和费用。
- `__init__.py`：`list_presets / get_preset / validate / pick / resolve / seed_style / design_note / kit_extras_js / demo_draw / has_kit / load_kit`。

## 1. 预置一览

“预览”列的图是固定 4 段分镜（「LLM 推理的 Prefill 和 Decode」）里 prefill 段的 4 张静帧（第 68、143、200、262 帧）。12 张都是“缓存 kit + 样张”：用第 7 节的缓存 kit（`presets/<id>/kit.js`）加设计步骤 STEP 2 只写的样张 draw()（`presets/<id>/sample.js`）渲染，和两种模式实际用的 kit 一致（editorial、neon-timeline、shotcraft-promo 三张在集成时用 `build_kits --stage previews` 重画，$0.93）。费用按 $5 / $25 每百万输入 / 输出 token 估算（Opus 级 Bedrock 价格的假设值）。

## 0. 用户怎么选

- 工作台：渲染方式选 Canvas 后，「画风」是一排带预览缩略图的卡片，第一张是「自动」，其余是下表 12 个预置；快速、精细两种模式都能选。
- API：`POST /api/jobs` 的 `style_preset`：`"auto"`（默认）或下表的 id，未知 id 返回 422。`GET /api/presets` 返回列表（id、名称、一句话说明、适合题材、预览图地址），`GET /api/presets/{id}/preview` 返回预览 jpg。
- 工作流：explainer.video 节点的 `style_preset` 参数（见 [WORKFLOW.md](WORKFLOW.md)）。
- 「自动」在分镜写好后按主题和分镜文字的关键词给每个预置的 `best_for` 打分（`presets.pick`），都不命中时用 `dark-keynote`。实际用的 id 记在 `job.json` 的 `preset_id`，作品页显示。验收里「区块链是怎么防篡改的」自动选到 `math-dark`（命中“函数”“哈希”一类词），「瑞利散射」见 [CANVAS_AGENTS.md](CANVAS_AGENTS.md#两种模式)。

| 预览 | id / 名称 | 适合 | 来源（作者 · 条目 · 许可） | 借鉴了什么 | 预览来源与费用 |
|---|---|---|---|---|---|
| ![dark-keynote](../server/app/canvas/presets/previews/dark-keynote.jpg) | `dark-keynote` 暗场科技发布会（默认） | AI、云、芯片、产品 | [@noah_z_zhang](https://x.com/noah_z_zhang/status/2104408692816765393) · awesome-opus5-5-videos · MIT（列表）/ 提示词归作者 | 纯黑底 + 细网格纹理 + 利落排版节奏 | 缓存 kit + 样张，$1.06（kit $0.80 + 样张 $0.26） |
| ![paper-ink](../server/app/canvas/presets/previews/paper-ink.jpg) | `paper-ink` 宣纸白描 | 中国历史、文化、古地图 | [@dotey](https://x.com/dotey/status/2103964025683927166)；古地图笔法参照 [@NFT_Chen](https://x.com/NFT_Chen/status/2107653056771068069) · awesome-opus5-5-videos · MIT / 归作者 | “宣纸白描”、朱印、书法大字关键词；淡墨山路 + 朱红路线 | 缓存 kit + 样张，$1.09（$0.73 + $0.37） |
| ![lacquer-gold](../server/app/canvas/presets/previews/lacquer-gold.jpg) | `lacquer-gold` 玄底泥金 | 朝代更替、文明史、年表 | [@dotey](https://x.com/dotey/status/2103964025683927166) · awesome-opus5-5-videos · MIT / 归作者 | “玄底泥金”、随时代变化的纹样边饰、朱印卷号 | 缓存 kit + 样张，$0.84（$0.54 + $0.29） |
| ![blueprint](../server/app/canvas/presets/previews/blueprint.jpg) | `blueprint` 工程蓝图 | 工程结构、硬件、架构 | [@heyiamnick](https://x.com/heyiamnick/status/2109174851412119558) · awesome-opus5-5-videos · MIT / 归作者 | 其中“蓝图”一段：同色网格每五格加重、白线框、虚线隐藏线、细斜线填充 | 缓存 kit + 样张，$1.02（$0.69 + $0.33） |
| ![chalkboard](../server/app/canvas/presets/previews/chalkboard.jpg) | `chalkboard` 黑板粉笔 | 课堂式原理、数学、科学 | [@superalesha](https://x.com/superalesha/status/2103052154931970412) · awesome-opus5-5-videos · MIT / 归作者 | 其短片里“黑纸粉笔”一段的质感 | 缓存 kit + 样张，$0.97（$0.66 + $0.31） |
| ![whiteboard](../server/app/canvas/presets/previews/whiteboard.jpg) | `whiteboard` 白板马克笔 | 流程、商业概念 | [@tak3sh8](https://x.com/tak3sh8/status/2103667481139441895)；用色约束参照 [@NFT_Chen](https://x.com/NFT_Chen/status/2107653056771068069) · awesome-opus5-5-videos · MIT / 归作者 | 手绘白板讲解；“白底黑马克笔、红色只强调关键点” | 缓存 kit + 样张，$0.89（$0.58 + $0.31） |
| ![flat-infographic](../server/app/canvas/presets/previews/flat-infographic.jpg) | `flat-infographic` 明快扁平信息图 | 科普、数据、少儿 | [@NFT_Chen](https://x.com/NFT_Chen/status/2107653056771068069)；旁证 [@HenrygSing](https://x.com/HenrygSing/status/2106208175792050247) · awesome-opus5-5-videos · MIT / 归作者 | “Kurzgesagt 式信息图、大数字”与“扁平 MG、纯色几何无描边” | 缓存 kit + 样张，$0.96（$0.69 + $0.27） |
| ![editorial](../server/app/canvas/presets/previews/editorial.jpg) | `editorial` 杂志社论 | 观点、商业、文化评论 | [@Gdgtify](https://x.com/Gdgtify/status/2103458245213929495) · awesome-opus5-5-videos · MIT / 归作者 | 原作三色（#102820 / #F4E9D5 / #F2B544）与“高反差衬线 + 粗体承重词 + 等宽小字” | 缓存 kit + 样张，$0.89（kit $0.58 + 集成时重画样张 $0.31） |
| ![neon-timeline](../server/app/canvas/presets/previews/neon-timeline.jpg) | `neon-timeline` 霓虹年表 | 科技史、发展历程 | [@rpa_dake](https://x.com/rpa_dake/status/2104466394859593915) · awesome-opus5-5-videos · MIT / 归作者 | 霓虹年号砸入 + 线描逐年补画；“气势来自砸下的间隔” | 缓存 kit + 样张，$1.35（kit $1.01，探针报错重写 1 次 + 集成时重画样张 $0.34） |
| ![pixel-16bit](../server/app/canvas/presets/previews/pixel-16bit.jpg) | `pixel-16bit` 16 位像素 | 游戏化讲解、科技史、轻松题材 | [@NFT_Chen](https://x.com/NFT_Chen/status/2107653056771068069)；同类 [@xodud_rkd](https://x.com/xodud_rkd/status/2106732228181160324)、[@PluginPlay__](https://x.com/PluginPlay__/status/2103910844677472343) · awesome-opus5-5-videos · MIT / 归作者 | “16 位像素典故、硬切”；像素版历史题材 | live kit 两次都在 32000 token 处截断（$1.67，未用）；kit 基础部分和样张为手写（`_hand/`），$0 |
| ![math-dark](../server/app/canvas/presets/previews/math-dark.jpg) | `math-dark` 深色数学动画 | 数学、物理、算法 | [@NFT_Chen](https://x.com/NFT_Chen/status/2107653056771068069)；同类 [@_eleanorina](https://x.com/_eleanorina/status/2107841006909653042) · awesome-opus5-5-videos · MIT / 归作者 | “3Blue1Brown 式：深色底、图形真实变换、公式逐项出现后定格” | 缓存 kit + 样张，$1.19（$0.53 + 样张 2 次 $0.66：第一次像普通暗色发布会，加画风提示重跑） |
| ![shotcraft-promo](../server/app/canvas/presets/previews/shotcraft-promo.jpg) | `shotcraft-promo` 电影感产品宣传 | 产品功能、开场 / 收尾 | [@Vincentwei1021](https://github.com/Vincentwei1021/video-shotcraft/blob/main/references/aesthetic-rules.md) · video-shotcraft · Apache-2.0；卡点排版参照 [@NFT_Chen](https://x.com/NFT_Chen/status/2107653056771068069) | Midnight 色板、审美准则 R1/R4/Q4/Q11、trailer-grammar / beat-cut 镜头卡的硬切与白闪 | 缓存 kit + 样张，$0.86（kit $0.58 + 集成时重画样张 $0.28） |

许可说明：awesome-opus5-5-videos 列表本身是 MIT，每条提示词归原作者。每个预置里存的是**我们自己的提炼描述**（配色、字体、动效、版式、纹理、要 / 不要），不含整段第三方提示词，引用不超过一个短语。仓库里不放、不外链任何第三方视频或图片；预览图都是我们自己渲染的。video-shotcraft 是 Apache-2.0，借用的是色值和规则思路，没有复制代码。

## 2. 怎么挑出来的

1. 用 `gh` 读两个源：awesome-opus5-5-videos 的 `data/videos.json`（703 条，按 `category` 和 `tech_tags` 过滤），video-shotcraft 的 `references/aesthetic-rules.md`、`references/shots/*`、`template/TEMPLATE.md` 和 `template/src/themes/palettes.json`（本机固定检出 `~/.cache/explainer-video/shotcraft` 3ac67b7，GitHub 上 main 为 4f1fa2d）。
2. 先排除 `threejs / shader / webgl` 标签的条目，再按画风关键词（宣纸、蓝图、粉笔、白板、霓虹、像素、编辑、Kurzgesagt、3b1b 等）找讲解类（explainer）和动效类（motion）里能用 Canvas 2D 画出来的样子。
3. 每种画风只留一个，偏向图示、步骤、对比、图表、时间线能用的；游戏类不收。

### 不可移植 / 没收的条目

| 条目 | 原因 |
|---|---|
| [@aichrislee 系列](https://x.com/aichrislee/status/2108347412636938609)（土星五号、V8 发动机、喷气发动机，three.js） | 依赖 Three.js 3D，Canvas 2D 不可移植 |
| [@dan__proggg 五重塔](https://x.com/dan__proggg/status/2106477834873274533)（three.js） | 同上 |
| @NFT_Chen 提示词集中的“WebGL 汉字演变”“three.js 手机爆炸图” | WebGL / Three.js |
| [@theparuchh 机械表](https://x.com/theparuchh/status/2105009470292013286)（WebGPU + WGSL） | GPU 着色器 |
| `3d` 类里带 `shader` 标签的 92 条 | GLSL 着色器，不可移植 |
| [@cyrilXBT 沙粒物理](https://x.com/cyrilXBT/status/2103532793406149036) 等物理模拟 | 10 万粒子实时模拟，帧不是 f 的纯函数，且不是讲解版式 |
| [@woojinrad 彩铅绘本](https://x.com/woojinrad/status/2106083299462455731) | 可移植，但纹理逐帧成本高，与 `paper-ink` / `whiteboard` 有重叠；12 个名额内没收 |
| @NFT_Chen 的“漫画分格（黑白网点 + 一个红色）”“等距 2.5D 流程”“彩色皮影戏” | 可移植，名额内没收；等距 2.5D 适合以后做“流程”预置 |
| [@so_ainsight 纸拼贴](https://x.com/so_ainsight/status/2103119227192225926) | 依赖 gpt-image 生成的素材 |
| Apple keynote 式产品片（[@GabZoFar](https://x.com/GabZoFar/status/2105657821475852359)、[@thejohnnyhuy](https://x.com/thejohnnyhuy/status/2104149060588282154)） | 依赖真实产品截图和 3D 页面相机；可用的节奏部分已并入 `shotcraft-promo` |
| 像素游戏（[@zacxbt](https://x.com/zacxbt/status/2103808699466944604) 巫师、[@MozeTech](https://x.com/MozeTech/status/2102913506815471882) 等） | 游戏而非讲解；像素画风由 `pixel-16bit` 覆盖 |

## 3. 预置文件格式

```json
{"id": "paper-ink", "name": "宣纸白描", "summary": "一句话：什么样子、适合什么题材",
 "best_for": ["history", "culture", "map", "story"],
 "layout_hints": ["title", "diagram", "steps", "quote", "end"],
 "source": {"repo": "yihui-dev/awesome-opus5-5-videos", "item": "https://x.com/...",
            "author": "@dotey", "license": "MIT (list) / prompt by its author", "derived": "借鉴了什么"},
 "theme": {"bg": "#efe6d2", "ink": "#2b2622", "dim": "#8c7f6d", "accent": "#b8322a",
           "accent2": "#3d5a6c", "font": "\"Noto Serif CJK SC\",\"Noto Sans CJK SC\",serif"},
 "type": {"title": 0.068, "subtitle": 0.046, "label": 0.034, "small": 0.028},
 "transition": {"in_frames": 16, "out_frames": 12, "enter": "...", "exit": "fade", "rule": "..."},
 "motion": {"ease": "easeInOutSine", "reveal_by": 0.6, "beat_lead_frames": 5, "rhythm": "..."},
 "background": "背景怎么画", "motifs": "反复出现的图形元素",
 "do": ["..."], "dont": ["..."],
 "prompt": "≤1200 字符，我们自己写的英文画风说明，原样给设计步骤",
 "kit_extras": "JS：若干顶层 function 声明（在 makeKit(T) 内部可见 T），如 grain / seal / bgGrid",
 "kit_extras_demo": "JS 语句：用 k = T.k 调用这些函数画一帧示意（测试和静态预览用）"}
```

约束（`validate()` 全部检查，测试对每个预置都跑一遍）：

- 颜色是 6 位或 3 位 hex；`type`、`transition.in_frames/out_frames`、`motion.reveal_by/beat_lead_frames` 都在 `design.CLAMP` 范围内（整数字段必须是整数），所以 `design.normalize_style` 不会改动它们。
- `motion.ease` ∈ `linear / easeOutCubic / easeInOutCubic / easeOutQuart / easeOutExpo / easeOutBack / easeInOutSine / steps`。
- 字体：每个字族都要在本机 `fc-list` 里（Noto Sans CJK SC、Noto Serif CJK SC、Noto Sans Mono CJK SC、Unifont 已装），必须含一个 CJK 字族，最后是通用字族。
- `kit_extras` 包成 `function makeKit(T) { <kit_extras> return {名字…}; }` 后通过 `page.check_js(kind="kit")`（无 Math.random、Date、定时器、DOM、网络；node --check 语法正确）；`kit_extras_demo` 包成 draw() 后通过 `check_js(kind="draw")`。随机数统一用各预置自带的 `rng(seed)`（mulberry32）。
- `prompt` ≤ 1200 字符；`source` 五个字段齐全，`item` 是 https 链接。

## 4. 接口（给接线步骤）

```python
from app.canvas import presets
presets.list_presets()            # [{id, name, summary, best_for, preview: 绝对路径 | None}]
presets.get_preset(pid)           # 完整 dict 的副本；未知 id -> KeyError
presets.resolve(style_preset, topic, scenes)  # None/"" -> None；"auto" -> pick()；已知 id -> 原样；未知 -> KeyError
presets.pick(topic, scenes)       # 关键词 / best_for 打分，没有命中时返回 "dark-keynote"；确定性
presets.seed_style(preset)        # design.normalize_style 之后的 style.json 起点（notes 写明预置名）
presets.design_note(preset)       # 一段提示词：主题值 + background + motifs + do/don't + prompt + kit 辅助函数清单
presets.kit_extras_js(preset)     # kit_extras 包成独立的 makeKit(T)
presets.validate(preset)          # [problems]
presets.has_kit(pid)              # presets/<id>/style.json 和 kit.js 都在
presets.load_kit(pid)             # (style, kit_js)；没有缓存 -> KeyError
```

集成分支 d3cd81c 已给 `make_design` 加了 `preset=` 参数（`design._preset_text` 只转发 name/label/desc/theme/type/transition/motion/notes/motifs，`seed_style` 用 theme/type/transition/motion），本库的字段与之对齐。

## 5. 设计步骤怎么用（给接线步骤的方案）

1. `JobIn.style_preset: str = "auto"`，取值 `"auto"`、某个预置 id，或 `""` 表示不用预置（保持现在的自由发挥）。pattern 建议 `^(auto|[a-z0-9-]{2,31})?$`，在 `create` 里用 `presets.resolve` 校验，未知 id 返回 422。
2. 流水线在分镜之后调用 `pid = presets.resolve(job["style_preset"], topic, scenes)`，把 `pid` 记进 job 和 `design/sample.json`。`"auto"` 先用 `pick()`；以后可以换成一次 Opus 选择（把 `list_presets()` 的 summary/best_for 和分镜标题给它，让它回一个 id 和理由）。
3. `make_design(ctx, log, feedback, preset=presets.get_preset(pid))`：预置的 theme/type/transition/motion 通过 `seed_style` 作为 style.json 起点；预置的提示词进设计提示词，优先级低于人工 `feedback`、高于模型自己的偏好。**建议 `_preset_text` 改为使用 `presets.design_note(preset)`**，否则 prompt、background、do/don't 和辅助函数清单都没有传给模型（见第 6 节）。
4. 审查：`REVIEW_SYSTEM`（样张审查）和全局审查（`review.py`）的提示词加一条 “preset adherence”：主题色、背景纹理、母题和 do/don't 是否符合预置，不符合记 `style` 类 warn。
5. Workbench：新建任务表单加画风选择器，显示 `list_presets()` 的预览图（`GET /api/presets` 返回列表，`GET /api/presets/{id}/preview` 返回 jpg）和“自动”选项；样张审核页显示当前预置名。

## 6. 预览生成时遇到的问题（接线 / 集成要知道）

- **整段 kit_extras 让模型逐字抄写会撑爆输出**。第一版 `design_note` 要求“把这些辅助函数原样放进 kit.js”，结果 paper-ink、chalkboard 的第 1 步（style + kit）都在 32000 token 处被截断，精简重试后又漏掉了函数。现在 `design_note` 只给函数清单（名字、参数、一句说明），让模型按需精简实现。更好的做法是由流水线把 `kit_extras` 程序化地拼进 kit.js（在模型写的 makeKit 返回对象上合并），这需要改 design.py，留给集成。
- **motif helper 名字写成组合字符串**：paper-ink 第二次 live 失败在 `kit is missing functions: wobblyLine / inkRect`，chalkboard 失败在 `chalkLine / chalkPath / chalkRect`。看起来模型在 `style.motifs[].helper` 里写了 “A / B” 这种合并名字，`probe_kit` 把它当成一个函数名去找。建议 `normalize_style` 拆分或拒绝含 `/`、`,`、空格的 helper 名。
- **math-dark** live 失败在 `kit is missing functions: axes, plotFn, formula`：模型在 kit_api 里列了预置的函数名但没实现（同样是第一版“原样抄写”提示的后果）。
- 预览 live 跑法：`RUN_LIVE=1 PRESETS=<id,…> EVP_LIVE_OUT=<dir> python -m pytest -q -s server/tests/live/test_canvas_presets_live.py`，默认 `PRESET_ROUNDS=1`（每个预置约 $0.85–1.1，被截断时约翻倍）。静态示意预览：`python -m app.canvas.presets._build previews <id…>`（不花钱）。8 个 static 预览以后应在 design.py 修好上面两点后用 live 跑法重做。
- 上面三条已由 `build_kits.py` 在缓存 kit 里解决（kit_extras 由代码合并、helper 名字拆开、只列 kit 真有的函数），见第 7 节；`test_canvas_presets_live.py` 是旧跑法，现在用 `build_kits.py`。

## 7. 缓存 kit（快速 / 精细模式共用，docs/CANVAS_MODES_CONTRACT.md §2）

每个预置预先生成一份和题目无关的 `style.json` + `kit.js`，放在 `presets/<id>/`，两种模式按 `preset_id` 直接 `presets.load_kit(pid)`，设计步骤不再现写 kit。

- `style.json`：已经过 `design.normalize_style`，带 `"preset": id`。`theme`、`type` 和 `transition` / `motion` 的数值字段固定为预置的值（模型改了也会被改回）。`kit_api` 列出 kit 返回的全部函数，含 `REQUIRED_API` 和预置的 `kit_extras` 辅助函数（说明以「画风预置 <id>：」开头）。`motifs` 只放签名是 `(ctx, x, y, size, opts)` 的母题；`kit_extras` 的函数签名各不相同，只列在 `kit_api` 里。
- `kit.js`：`function __modelKit(T) {…}`（设计步骤 STEP 1 写的 kit）+ `function __presetKit(T) {…}`（预置的 `kit_extras` 原样放进去）+ `function makeKit(T) { return Object.assign({}, __modelKit(T), __presetKit(T)); }`，名字冲突时以预置为准。合并只有一套代码：`design.merge_extras`（幂等，先拆开旧格式再合并，所以辅助函数只出现一次）；`presets.load_kit` 每次都经过 `design.finish_style` + `design.merge_extras`，提交的文件就是它们的输出（`test_cached_kit_files_are_the_final_form_merged_once` 对 12 个预置逐一检查）。只依赖参数的整屏背景函数（`design.STATIC_BG`：paperFiber、grain、chalkDust、bgGrid、vignette、scanlines…）包了一层 `__memoBg`：同样的参数第一次画进 OffscreenCanvas，之后每帧 drawImage（像素和直接画一致，有测试）。每份 kit 都通过 `page.check_js(kind="kit")`、运行时函数名检查（`Object.keys(T.k)`）和 `design.probe_kit`。
- `sample.js`：预览用的样张 draw()（prefill 段），设计步骤 STEP 2 对着冻结的缓存 kit 写的。

生成（`server/app/canvas/presets/build_kits.py`；只有设置 `RUN_LIVE=1` 才调 Bedrock，费用超过 `--budget`（默认 $12）后就不再发新的调用）：

```
cd server
RUN_LIVE=1 python -m app.canvas.presets.build_kits [id…] --stage kits|previews|all [--budget 12] [--parallel 4] [--note "给样张的额外提示"]
python -m app.canvas.presets.build_kits [id…] --stage check [--render]   # 不花钱：检查缓存 kit，--render 用 sample.js 重画预览
python -m app.canvas.presets.build_kits pixel-16bit --stage hand          # 不花钱：用 _hand/ 的手写基础 kit
```

kit 阶段的做法：调用 `design.make_kit`（集成后 build_kits 不再有自己的合并 / 规整代码），跑在一个和题目无关的 6 段版式目录分镜上（标题、三部分图示、四步、对比、大数字、小结），提示词里加了两条：一是“这份 kit 会缓存下来，任何题目都用它，所以母题要通用”；二是“预置的辅助函数由代码拼进 kit，不要自己实现”（`design_note` 去掉了“实现这些函数”那段）。kit 大小上限从 320 行 / 15000 字符收到 240 行 / 12000 字符。探针报错时带着问题重写 1 次。`python -m app.canvas.presets.build_kits --stage migrate` 不花钱，把缓存文件重写成 `load_kit` 的形式（合并格式改了之后用）。

本次生成（2026-12-04）：12 个预置共 $11.85（按 $5 / $25 每百万 token 估算）。11 个是模型写的 kit，neon-timeline 第一次探针报错，重写 1 次后通过。pixel-16bit 两次都在 32000 输出 token 处截断（看得见的文本只有约 14k–20k 字符，其余是看不见的推理 token），所以它的基础 kit 和样张是手写的（`_hand/`），检查和其他预置一样。kit 调用的输出 token 大多在 22k–30k，样张调用在 6k–10k。
