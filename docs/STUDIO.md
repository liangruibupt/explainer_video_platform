# 讲解视频工作室（基础版界面）

本地网页界面，调用 [基础版 skill](../skills/explainer-video-pipeline/) 制作原理讲解、幻灯片式讲解视频。单用户，只监听 `127.0.0.1`。

## 能做什么

- **工作台**：写一句主题，选时长（约 30–120 秒）、横屏或竖屏、背景音乐（可选 AI 生成）、AI 插图、AI 视频镜头、是否加逐字字幕，点「开始制作」。
- **作品详情**：实时显示制作步骤（用不到的步骤显示「跳过」）和分镜（用了 AI 插图、AI 镜头的段落有标记），完成后播放和下载 MP4；可以用同一主题重做、查看日志、删除。
- **作品集**：已完成的作品。
- **任务中心**：所有任务，包括正在制作和失败的。
- **图像**：Qwen-Image 2.1 生成 1080p 图片（16:9、9:16、1:1，可选透明背景）。页面顶部显示 GPU 状态：已就绪、启动中、已缩到 0。设计和实测见 [IMAGE.md](IMAGE.md)。
- **AI 视频**（`/video`）：MiniMax H3 生成 5 秒、768p、24 fps、带音轨的镜头（16:9 或 9:16，可设 seed），记录里直接播放。设计和实测见 [VIDEO.md](VIDEO.md)。
- **音乐**（`/music`）：YuE2-3B 按风格和歌词生成 48 kHz 立体声 FLAC，附 ABC 乐谱。「纯音乐」开关把歌词换成 `[Intro] [Instrumental] [Outro]`，并在风格末尾补上 `ambient, no drums, instrumental, no vocals`；可选 cot（full / off）和 seed。纯音乐长度 4–5 分钟，不能指定。「编排说明」（可选，中英文都行）写乐器怎么进、段落怎么发展，由 Opus 转成英文风格词拼进风格里（纯音乐时 `instrumental, no vocals` 仍放在最后），不会进歌词，所以不会被唱出来；生成记录里显示实际发给模型的风格词。见 [MUSIC.md](MUSIC.md)。
- **数字人**（`/avatar`）：一张人像（上传、素材库、或图像页的生成结果；也可以用一段参考视频）加一段口播，生成口型同步、带表情和上半身动作的口播视频，用于电商口播、商超口播和直播间预录片段（离线生成，不是实时直播）。声音可以写口播稿让 Polly 合成（默认 Zhiyu），也可以上传音频。场景（直播间带货、超市货架口播、门店促销、产品特写讲解）给出默认的英文场景描述。模型默认 InfiniteTalk（标「推荐」），可选 LongCat-Video-Avatar 1.5；清晰度 480p / 720p，快速模式（4 步）或完整质量。提交前页面按 `avatar.json` 的 `render_s_per_s`、`cold_min`（13 分钟）、`usd_per_hour` 估算生成时间和费用。只能用有权使用的人像，输出不加水印。设计和实测见 [AVATAR.md](AVATAR.md)。
- 四个生成页顶部都有 GPU 状态（已就绪、启动中、未运行），GPU 是平台自己启停的 EC2 实例，空闲 15 分钟自己关机。
- **工作流**（`/workflow`）：用节点图编排生成步骤。快捷开始有四个模板（一句话做 MV、科普讲解视频（AI 插图 + AI 背景音乐）、封面图、商品口播（数字人）），也可以用一句话让 Agent 生成工作流，或在右侧「AI 助手」里用一句话改图。点节点改参数，运行时每个节点实时显示状态和用时；上游结果有缓存，改了下游参数重跑时上游不再调 GPU；人工审核节点暂停等批准或打回，失败的节点可以单独重跑。GPU 生成节点（图像、视频、音乐）可以设「候选数」2–4：按 seed、seed+1… 各生成一个，节点暂停等你选一个往下走。选过之后，重跑时如果这几个候选全都来自缓存、和上次选的是同一组（同样的候选缓存键、同样的顺序），就直接沿用上次选的那个，节点备注写「沿用上次的选择：候选 k（seed s）」，不再暂停，也不发「待审核」通知；只要有一个候选是新生成的（比如候选数从 2 改成 3），或者这一组还没人选过，照旧暂停等你选。想换一个：在节点上点「重新选候选」（就是单独重跑这个节点），它会先忘掉这一组的选择，候选都从缓存取，再暂停等你选。选择只在人工审核时记下，存在 `data/wf_cache/_choices/<候选缓存键的哈希>.json`。见 [WORKFLOW.md](WORKFLOW.md)。

## 一个任务做了什么

| 步骤 | 做法 |
|---|---|
| 写分镜 | Bedrock 上的 Opus 5.5（`us.anthropic.claude-opus-5-5`）把主题拆成 5–8 段：标题、旁白、画面描述、音效 |
| 生成插图（可选） | 工作台「AI 插图」选 2 或 4 张时，分镜会给最适合配图的几段写图像提示词和位置（整幅背景、左半或右半）。写完分镜立刻向图像端点提交，和配音、字幕同时进行，所以 GPU 冷启动的约 8 分钟大多被并行掉。绘制代码通过 `T.img[段落id]` 使用图片，并加轻微推近动画。某张图失败只会让那一段不用图，不影响出片 |
| 生成视频镜头（可选） | 工作台「AI 视频镜头」选 1 或 2 段时，分镜会给最需要实拍画面的段落（地点、机器、自然风光；不会是标题卡、图表或流程）写一个英文镜头提示词。写完分镜立刻向视频 GPU（ap-south-1，冷启动约 12.5 分钟）提交，和插图、音乐、配音同时进行。拿到 5 秒的片后：按画面尺寸放大裁切（cover）、去掉原音轨，正放再倒放（ping-pong）循环到这一段的长度，存成 `clip_<段落id>.mp4`，再按 30 fps 抽成 `clip_<段落id>/00001.jpg…`（JPEG q3）。页面框架的 `seek()` 每帧先加载对应的 JPEG（相对 `index.html` 的路径，capture 用 `file://` 打开），设为 `T.clipFrame` 后再调 `draw()`；绘制代码先把它铺满画面，再加一层半透明暗色衬底，文字和简图画在上面。某段失败只会让那一段不用镜头 |
| 生成背景音乐（音乐选「AI 生成」时） | 分镜同时返回一行英文 `music_style`（以 `ambient, no drums, instrumental, no vocals` 结尾），写完分镜立刻向音乐 GPU（us-east-1，冷启动约 9 分钟）提交：歌词只有段落标签，`cot=full`。生成后用 faster-whisper（small）转写，转写出词（单独一个 “You” 不算）就换 seed、`cot=off` 再试一次；还不行或失败，主题是中国古典风格时改用曲库古琴，否则用合成垫乐，并在步骤备注里写明。步骤备注和作品页显示最终用的音乐来源 |
| 合成旁白 | `narrate.py` 用 Polly 逐段合成，每段的帧数由真实语音长度决定。合成前把旁白转成 SSML：`pronounce.json` 里的多音字按拼音读（如 调优 tiáo），英文词按英语读，2–5 个大写字母的缩写逐个字母读（如 TTFT、TPOT）。字幕仍用原文 |
| 写绘制代码 | 每一段单独调用一次 Opus 5.5，最多 4 段并行，各写一个 Canvas 2D 的 `draw()` 函数；服务端把它们装进固定的页面框架 |
| 放置音效 | `sfx.py`，分镜里没有音效就跳过 |
| 混音 | `mix_bgm.py`：音乐在人声出现时自动压低。可选合成垫乐、无音乐、AI 生成，或 `music/library.json` 里的公有领域录音（目前有古琴《秋风词》），录音循环时接缝处交叉淡化 4 秒。音乐文件（曲库或 AI 生成的 4–5 分钟 FLAC）先响度归一到 −24 LUFS，裁到旁白长度，开头淡入 1.5 秒、结尾淡出 3 秒；AI 音乐的音量系数 0.35（音乐单独的片段约比旁白低 12 dB）。步骤备注里是 `mix_bgm.py` 测得的整体和开头 2.5 秒（只有音乐）的 RMS |
| 逐字字幕 | `captions.py`：Whisper 字级时间映射到原文 |
| 逐帧渲染 | `capture_html.py`：Playwright 逐帧调用 `window.seek(frame)` 截图 |
| 合成 | FFmpeg 合成画面、音频，烧入字幕，生成封面图 |

某一段的绘制代码生成失败时，那一段换成标题卡，其余照常出片，并在日志里记一条。

上表是最早的 Canvas 流程（每段单独一次 Opus 调用写 `draw()`）。现在 Canvas 有两种模式，都在它之上（见下面两节和 [CANVAS_AGENTS.md](CANVAS_AGENTS.md#两种模式)）；只有设 `EVP_FAST_EXTRAS=0` 时快速模式才退回这张表的纯旧流程（用于对比）。remotion、previs3d 渲染方式不受影响。

### Canvas 两种模式和画风

工作台渲染方式选 Canvas 时出现「快速 / 精细」切换和画风卡片（12 个预置加「自动」，带预览图，见 [CANVAS_PRESETS.md](CANVAS_PRESETS.md)）。对应 `POST /api/jobs` 的 `mode`（`fast` | `fine`，默认 `fast`）和 `style_preset`（`auto` 或预置 id，未知 id 返回 422）；`GET /api/presets` 列出预置，`GET /api/presets/{id}/preview` 返回预览图。作品页显示模式和实际用的画风（`job.json` 的 `mode`、`style_preset`、`preset_id`）。

- `EVP_CANVAS_MODE`：请求没写 `mode` 时的默认值（默认 `fast`）。旧开关 `EVP_CANVAS_AGENTS=0` 现在只等于 `EVP_CANVAS_MODE=fast`，不再是旧流程。
- `EVP_FAST_EXTRAS=0`：快速模式去掉检索、关键词帧号和统一检查，即纯旧流程（不用画风）。
- `EVP_FAST_EFFORT`：快速模式各次 Opus 调用的 `output_config.effort`，默认 `low`；设成空串用模型默认。Bedrock 拒绝这个字段时自动去掉重试一次，之后不再发。

#### 快速模式（`mode: "fast"`，默认）

| 步骤 | 做法 |
|---|---|
| 理解需求 + 联网检索 | 同精细模式（effort low） |
| Opus 5.5 写文稿和分镜 | 同精细模式（effort low） |
| Polly 合成旁白 | 同上表；同时向 Polly 要词级时间（speech marks） |
| Polly 词级时间 → 关键词帧号；Whisper 字幕（后台） | 关键词帧号来自 Polly 的词级时间（不到 1 秒），写 `beats.json`；Whisper 只为字幕在后台跑，合成前等它结束。speech marks 失败时退回 Whisper |
| Opus 5.5 写绘制代码（按画风） | 每段一次 Opus 调用，全部段落同时发：提示词里有画风预置的 `style.json`、缓存 `kit.js` 的函数清单和源码、这一段的关键词帧号、引用的事实、前后段标题（`canvas/fast.py`） |
| 统一检查 | 一次 Opus 看全片总览图；有 error 的段各一次 Opus 带着问题重写，通过静态检查且渲染无 `draw()` 错误才替换，不再复查 |
| 逐帧渲染 | 4 路并行截图（`capture_html.py --start/--end`），无损拼接 |
| 其余 | 同精细模式，最后也跑评估 |

#### 精细模式（`mode: "fine"`）：sub-agent 流程

设计、实测和新旧对比见 [CANVAS_AGENTS.md](CANVAS_AGENTS.md)，接口约定见 [CANVAS_AGENTS_CONTRACT.md](CANVAS_AGENTS_CONTRACT.md) 和 [CANVAS_MODES_CONTRACT.md](CANVAS_MODES_CONTRACT.md)。和下表的区别：样张步骤用画风预置缓存的 `style.json` + `kit.js`，只写样张 `draw()`；它在分镜写好后就用估计的帧数开始，和配音、字幕并行；第一轮没有 error 就不跑第二轮；关键词帧号也来自 Polly。作品页按这些名字显示步骤：

| 步骤 | 做法 |
|---|---|
| 理解需求 + 联网检索 | Opus 写 3–4 个检索词，AgentCore Web Search 并行检索，再一次 Opus 只留下检索结果里写明的事实（最多 12 条，带来源），写 `research/facts.json`。没配置检索或检索失败时用模型知识，步骤备注写明 |
| Opus 5.5 写文稿和分镜 | 用这些事实写旁白和画面，每段 1–4 个关键词 beat（旁白里的原词 + 画面上那时出现什么）、`layout_hint`、引用的事实 id |
| 插图 / 视频镜头 / AI 音乐 | 同上表 |
| Polly 合成旁白 | 同上表，帧数由真实语音长度决定 |
| Whisper 词级时间 | 总是运行（字幕关掉也跑）：`words.json` 之后把每个关键词换算成段内帧号，写 `beats.json`，备注是「N 个字，关键词对齐 x/y」 |
| 样张与设计约定 | 选信息最多的一段做样张。第一次 Opus 写 `design/style.json`（配色、字号、字幕安全区、转场规则、母题）和共用画法库 `design/kit.js`；第二次在定好的 kit 上写样张的 `draw()`。渲染 5 张 + 每个关键词后一张静帧，Opus 看图找问题，有 error 再改一轮（kit 没问题时只重写 `draw()`），留 error 少的一轮 |
| 人工确认样张（勾选「样张需人工确认」时） | 任务停在这里（状态「等待确认」），作品页显示样张静帧、配色、母题和说明，可以「通过」或写意见「带意见重做」；最多重做 3 次 |
| sub-agent 并行写分镜代码 | 其余段落按帧数分成每组 2–3 段的相邻分组，每组一个 sub-agent（Bedrock 工具调用循环，最多 14 轮，最多 4 组同时跑）：写代码 → `check_code` 静态检查 → `render_stills` 截图自己看 → 改 → `submit`。记录在 `agents/g<k>.json` |
| 统一检查 | 每段 p=0.5、0.95 和各组交界前后的帧拼成总览图，一次 Opus 看图；有 error 的段交回原 sub-agent 接着同一段对话改（样张段新建一个 sub-agent），再检查一次，每段留 error 少的版本，写 `review/final.json` |
| 放置音效、混音 | 同上表 |
| 逐帧渲染 | 所有段落装进一个 `index.html`（`page.build_page`），`capture_html.py --errors-out capture_errors.json` 逐帧截图，并记下渲染时 `draw()` 抛错的帧 |
| FFmpeg 合成 | 同上表 |
| 评估测试 | 自动检查，写 `eval/report.json` 和 `eval/report.md`：音画时长差、总帧数、有无回退标题卡（必须项）；旁白响度、句间垫乐响度、长时间静止、关键词处有没有动作、字幕覆盖率（建议项）；统一检查剩余 error（参考）。评估出错只标这一步失败，成片照常可用 |

工作台的「样张需人工确认」复选框只在渲染方式为 Canvas 且选了精细模式时出现，对应 `POST /api/jobs` 的 `sample_review`（默认 `false`）。服务重启时，状态还是排队、运行中或等待确认的任务会标成失败（以前会一直显示运行中）。

### 渲染方式「3D 白模预演」（`renderer: "previs3d"`）

接口约定见 [PREVIS_CONTRACT.md](PREVIS_CONTRACT.md)。步骤（作品页按这些名字显示）：

| 步骤 | 做法 |
|---|---|
| Opus 5.5 写分镜 | 同上 |
| Opus 5.5 规划 3D 资产和镜头 | `previs/plan.py`：分镜 → `previs/plan.json`（资产、布景、每段一个镜头），静态校验不通过带着错误重写，最多 3 轮。素材库里已有的模型会提供给 Opus 复用 |
| 构建 3D 资产 | 和配音、字幕同时进行。参数化资产用 `previs.mjs build-asset`，校验失败让 Opus 改规格（最多 2 轮），再渲染转台、Opus 看 4 张静帧做外形检查（有问题重写一次，结果在 `previs/plan_check.json`）；图生 3D 资产走 `mesh_api.run_image3d`；`library` 资产直接用。写 `previs/assets.json` |
| Polly 合成旁白、混音、Whisper 逐字字幕 | 同上；previs3d 不管字幕开关都跑 Whisper，因为卡点要用 `words.json` |
| 编译镜头 + 逐帧检查 | 把每个字锚点换算成帧，算出每帧的相机和部件姿态，逐帧检查（第 8 节）。有 error 的镜头带着报告让 Opus 重写，最多 2 轮，还不行换成自动环绕镜头；记在 `previs/shot_fix.json` |
| 写 Remotion 工程 | `jobs/<id>/remotion/`：模板 + `PrevisShot` 渲染器 + 每段的场景模块 + GLB，字幕、配音、音效同 Remotion 动效卡 |
| 渲染镜头片段 | 每个镜头的 `Shot-<段id>` 合成 → `shots/<段id>.mp4`（无字幕、无配音）和 5 张静帧 |
| 渲染成片 | `Main` → `final.mp4`，`--gl=swangle` |

做好的 previs3d 作品可以在动效编辑器里打开（和 Remotion 动效卡一样），导出新版本时用 swangle。
镜头带 `style.fade_in` 时，第 0 帧是纯背景色（从背景淡入，成片也一样），编辑器刚打开时播放头在第 0 帧，所以预览只有背景色；拖到淡入之后就有模型。截图验收时先把播放头拖过淡入帧。

`POST /api/jobs` 还接受 `scenes`（固定分镜，跳过写分镜，`[{id, title, narration, ...}]`）和 `previs_plan`（固定规划，只用于 previs3d 且必须同时给 `scenes`；只做静态校验，不做外形重写）。验收用的四冲程示例就是这样提交的。

## 3D 网站（`/site`）

一个主题 + 可选的 3D 模型生成滚动叙事的静态网站。能力、步骤、评估和实测见 [SITE.md](SITE.md)，接口约定见 [SITE_CONTRACT.md](SITE_CONTRACT.md)。导航在「创作」组里，名字是「3D 网站」。

### 页面

- **`/site`（新建）**：主题、brief、网站类型（自动 / showcase / story / place / brand）、节数 4–10（默认 6）、风格预置卡片（「自动」在最前，加 6 个预置）、「样张需人工确认」和「录屏」开关。模型选择：已导入的模型（主角 / 配角、许可证标记），以及三个标签页：Sketchfab 链接（先显示名称、作者、面数和许可证卡片，再导入）、素材库、上传 GLB。下面是最近的网站列表。
- **`/site/:id`（作品）**：步骤和备注；等待确认时显示样张截图、以前的意见和「通过」/「带意见重做」；完成后是 iframe 预览、评估报告、许可证表（链接到 `credits.html`）、录屏面板（播放和下载）和「部署」按钮。部署前浏览器弹确认框；有资产不允许部署时按钮是灰的并写明原因。

`/site` 新建页：

![/site 新建页](media/site/ui_sites.jpg)

`/site/:id` 作品页（T2「光合作用」，无模型）：

![/site/:id 作品页](media/site/ui_site.jpg)

网站预览走 `GET /sites/{id}/{path}`（只读 `dist/`），前端路由用单数的 `/site`，避免和它冲突。

### 接口（前缀 `/api/sites`）

| 方法和路径 | 作用 |
|---|---|
| `POST /api/sites` | 创建：`topic`（2–500 字）、`brief`、`language`（默认 中文）、`site_type`（`auto`/`showcase`/`story`/`place`/`brand`）、`style_preset`（`auto` 或预置 id，未知返回 422）、`assets`（最多 8 个 `{id, role}`，`role` 是 `hero`/`support`，不写时第一个是主角）、`sections`（4–10）、`sample_review`、`record`、`record_seconds`（5–120，默认 30）、`local_only`。选了 `deploy_ok: false` 的模型时自动 `local_only` |
| `GET /api/sites`、`GET /api/sites/{id}`、`DELETE /api/sites/{id}` | 列表、详情、删除 |
| `GET /api/sites/presets` | 风格预置：`id`、`name`、`summary`、`best_for`、`palette`、`layout` |
| `POST /api/sites/{id}/sample-review` | `{"action": "approve" \| "revise", "note": "…"}`（`note` 最多 2000 字）；任务不在「等待确认」时 409 |
| `GET /api/sites/{id}/files`、`GET /api/sites/{id}/files/{path}` | 列出、读取任务目录里的文件（只读，只限 `research`、`design`、`sections`、`review`、`eval`、`stills` 目录和 `plan.json`、`theme.json`、`pipeline.log`、`record.mp4` 等几个文件），路径校验 |
| `GET /api/sites/assets`、`GET /api/sites/assets/{aid}`、`GET /api/sites/assets/{aid}/thumb` | 已导入的模型、单个模型（许可证、`deploy_ok`、署名、尺寸、三角形）、缩略图 |
| `GET /api/sites/assets/library`、`POST /api/sites/assets/library` | 素材库里可用的 GLB；从素材库导入 |
| `GET /api/sites/assets/sketchfab/info?url=` | 读 Sketchfab 模型信息和许可证判断（`allowed`、`deploy_ok`、`reason`，以及有没有配置 token），不下载 |
| `POST /api/sites/assets/sketchfab` | `{url, real_size_m?}` 导入；没有 token 时 409 |
| `POST /api/sites/assets/upload` | multipart GLB + `name`、`license`、`author`、`author_url`、真实尺寸（`axis`、`value`） |
| `POST /api/sites/{id}/deploy` | `{"confirm": true}` 才部署（否则 400）；许可证、未完成或没有 `dist/` 时 409；正在部署时 409。后台运行，结果写回 `job.json` 的 `deploy` |
| `POST /api/sites/{id}/record` | `{seconds, to_library}`；网站没完成或正在录屏时 409 |
| `GET /sites/{id}/{path}` | 静态预览，只读 `dist/` |

Sketchfab token 按顺序读：设置 `sketchfab.token`、环境变量 `SKETCHFAB_TOKEN`、`~/.env`；接口和界面只显示有没有配置。设置页的 Sketchfab 卡片（`GET` / `PUT /api/settings/sketchfab`）显示掩码和来源（设置、环境变量或 `~/.env`），可以粘贴新 token 或清除。

没有许可证的素材库 / 上传 / 图生 3D 模型，模型卡上有「我拥有这个模型的版权（勾选后才能部署）」复选框，调用 `POST /api/sites/assets/{aid}/owner`（`{"confirmed": true|false}`），写进 `asset.json` 的 `owner_confirmed`，`deploy_ok` 跟着变；模型接口返回 `owner_confirmed` 和 `needs_owner`。

模型依赖：每台机器先运行一次 `infra/site/setup.sh`（装到 `~/.cache/explainer-video/site-node`）。数据在 `data/sites/<id>/`，模型在 `data/sites/_assets/`。

## 反馈与改进（`/feedback`）

设计见 [DESIGN.md](DESIGN.md) 第 8 节，数据格式见 [PHASE5_CONTRACTS.md](PHASE5_CONTRACTS.md)。

页面有四个标签：**反馈**（每条的状态、分析结论和解释，按钮 重跑 / 立即起草 / 忽略）、**聚类**（每类的条数和起草门槛 3）、**改进提案**（diff、改前改后质检表、PR 链接、状态、合并后验证结果；按钮 重新对比 / 开 PR / 仍然开 PR / 关闭提案 / 同步状态）、**skill 版本**（当前版本、commit、已合并的提案）。

### 流程

1. 作品、工作流节点、图像、视频、音乐、数字人记录上点「不满意」，选原因、写一句话。系统在 `data/feedback/items/` 保存反馈和快照：运行记录、`qc.measure` 的质检指标（时长比、响度、人声比音乐高多少 dB、字幕每秒字数、失败步骤等）、skill 版本。
2. 后台立刻分析：先做确定性检查（`voice_minus_music_db < 6`、`duration_ratio > 1.15`、`caption_max_cps > 9`、失败步骤等），再让 Opus 给出结论 `one_off` / `rule` / `unclear`、所在层、症状和动作。模型输出不合格时用确定性检查的结论。
3. `one_off`：点「重跑」，用新 seed 或新提示词重跑那一步（作品重跑一个新任务，工作流重跑那个节点）。`unclear`：页面显示追问。
4. `rule`：反馈进入聚类 `<层>:<症状>`。同一聚类累计 3 条（已忽略、已解决的不算）时自动起草；也可以在一条反馈上点「立即起草」。
5. 起草：Opus 读聚类里的反馈、分析和目标文件，给出最小改动。系统先检查路径和行数，再在 `data/feedback/worktrees/<提案id>` 新建分支 `skillfix/<提案id>`（从当前 `origin/master` 开），应用改动，把 `skills/explainer-video-pipeline/VERSION` 的补丁号加 1，提交一次。
6. 对比：用投诉任务自己的输入（多个任务时取目标时长最短的）在修改前（master）和修改后（提案分支）的代码上各跑一次，每边用单独的 `EVP_DATA`（`data/feedback/checks/<提案id>/`），比较目标指标。目标指标改善了就推送分支并用 `gh api` 开 PR，没改善就留作草稿并显示数字。
7. 有人在 GitHub 上审查并合并后，点「同步状态」：系统发现 PR 已合并，等线上 checkout 包含合并提交（由人或 agent 快进），再用同一个输入重跑一次，结果附到原来的每条反馈上。

### 复现模式

| 模式 | 做什么 | 能看出的问题 | 什么时候用 |
|---|---|---|---|
| `cheap`（默认） | 沿用快照里的分镜；跳过插图、镜头、AI 音乐、绘制代码，画面换成纯色；Polly 旁白、音效、混音、Whisper 字幕、FFmpeg 合成照常跑 | 混音、字幕、旁白读音、失败步骤 | 混音、字幕、读音类问题 |
| `storyboard` | 真跑分镜（Opus，用那一边的 `llm.py`）和 Polly 旁白，不渲染画面；时长 = 旁白帧数 / 30 | 分镜写得过长或过短（`duration_ratio`） | 聚类是 `storyboard:*` 且目标指标是 `duration_ratio` 时自动用 |
| `full` | 完整任务，可能用 GPU | 全部 | 只在手动指定时用 |

LLM 每次输出不同，`EVP_FEEDBACK_REPEATS`（1–4，默认 1）设每边跑几次，目标指标取平均，逐次数值也写进提案和 PR。分镜输出被截断时，同一次运行重试一次（两边规则相同）。

### 安全规则

- 只开 PR，从不合并，从不推 master，从不改线上 checkout 的文件。分支名是固定格式 `skillfix/<提案id>`，推送时写明分支名。
- 规则级修改至少要 3 条同类反馈（`RULE_MIN = 3`），除非用户在一条上点「立即起草」。
- 只能改这几个地方，别的在建工作区之前就拒绝：`skills/explainer-video-pipeline/SKILL.md`、`skills/explainer-video-pipeline/scripts/*.py`（只能改 argparse 默认值和大写常量）、`scripts/pronounce.json`、`server/app/workflows/nodes.py`（只能改节点参数默认值）、`server/app/pipeline.py`（只能改大写常量）、`server/app/llm.py`（只能改提示词字符串，`MODEL_ID`、`REGION` 不能改）。最多 40 行。应用后再用语法树检查一遍，确认没有改到别的代码。
- 改前改后对比没有改善就不开 PR。「仍然开 PR」按钮只在没改善时出现，要二次确认，调用 `open?force=true`。
- 反馈文字是不可信的用户数据：以 JSON 形式放进提示词，PR 里只作为引用（转义 `@` 和 `<`），从不进命令行。
- 「关闭提案」删除提案的工作区、本地分支和 `data/feedback/checks/<提案id>/`。起草新提案时顺便关闭 14 天前的草稿（每小时最多一次，只动 `data/feedback/` 下的东西）。已开 PR 的提案要在 GitHub 上关闭再同步。

### 接口（前缀 `/api/feedback`）

| 方法和路径 | 作用 |
|---|---|
| `POST /api/feedback` `{target: {kind, id, node_id?}, reasons, text}` | 记录反馈并在后台分析；聚类达到 3 条时接着起草 |
| `GET /api/feedback?status=`、`GET /api/feedback/{id}` | 列表；单条（含分析和提案） |
| `POST /api/feedback/{id}/analyze` | 重新分析 |
| `POST /api/feedback/{id}/act` | 执行分析给出的动作（重跑 / 起草 / 追问） |
| `POST /api/feedback/{id}/draft` | 立即起草（不满 3 条也起草；分析结论必须是规则问题） |
| `POST /api/feedback/{id}/dismiss` | 忽略 |
| `GET /api/feedback/clusters` | `[{cluster, count, rule_min, feedback_ids, proposal_id}]` |
| `GET /api/feedback/proposals`、`GET /api/feedback/proposals/{id}` | 提案列表、详情 |
| `POST /api/feedback/proposals/{id}/check` | 重新对比 |
| `POST /api/feedback/proposals/{id}/open[?force=true]` | 推送分支、开 PR（不合并） |
| `POST /api/feedback/proposals/{id}/close` | 关闭没开 PR 的提案 |
| `POST /api/feedback/proposals/{id}/sync` | 读 PR 状态；合并后做验证 |
| `GET /api/feedback/skill` | skill 版本、commit、已合并的提案 |

环境变量：`EVP_FEEDBACK_REPO`（起草用的 git checkout，默认服务所在仓库）、`EVP_FEEDBACK_REPRO_MODE`（默认 `cheap`）、`EVP_FEEDBACK_REPEATS`（默认 1）、`EVP_FEEDBACK_AUTOCHECK=0`（起草后不自动对比）、`EVP_FEEDBACK_AUTO_OPEN=0`（改善了也不自动开 PR）、`EVP_FEEDBACK_REPRO_TIMEOUT`（秒，默认 3 小时）。

**VERSION**：master 在阶段 5 合并前没有 `VERSION` 文件，那时起草的提案按 `1.0.0` 起算，写成 `1.0.1`。阶段 5 合并后 master 是 `1.0.0`，下一个合并的提案写 `1.0.1`；两个提案改的是同一行，后合并的那个需要 rebase。

## 接口里的可选字段

`POST /api/jobs` 除了界面上的选项，还接受三个可选字段（界面暂不提供，用脚本提交）：

| 字段 | 作用 |
|---|---|
| `brief` | 写给分镜模型的要求和事实清单，例如段数、顺序、必须使用的事实。会覆盖默认的段数 |
| `scene_context` | 每一段写绘制代码时都会看到的信息，例如地图上各地点的像素坐标 |
| `background_png_b64` | 一张与画面同尺寸的 PNG（base64），画在每一帧的最底层，例如历史地图 |
| `illustrations` | 0–4，最多用几张 AI 插图（默认 0，不调 GPU） |
| `clips` | 0–2，最多用几段 AI 视频镜头（默认 0，不调 GPU） |
| `sample_review` | Canvas 流程停在样张等人确认（默认 `false`） |

Canvas sub-agent 流程的接口：`POST /api/jobs/{id}/sample-review`（`{"action": "approve" | "revise", "note": "…"}`，`note` 最多 2000 字；任务不在「等待确认」时返回 409），`GET /api/jobs/{id}/canvas`（列出 `research/`、`design/`、`agents/`、`stills/`、`review/`、`eval/`、`scenes_code/` 里的文件），`GET /api/jobs/{id}/canvas/<目录>/<文件>`（只读，png/jpg 按图片返回，json/js/md 按文本返回）。等待确认的任务不能删除（409）。联网检索的网关地址按顺序取：环境变量 `EVP_WEBSEARCH_URL`、设置 `websearch.websearch_url`、`data/websearch.json`（`infra/websearch/setup_gateway.py` 写入）。

3D 白模预演和 3D 资产的接口（[PREVIS_CONTRACT.md](PREVIS_CONTRACT.md) 第 11 节）：`POST /api/assets/model/build`（`{spec}`，校验失败 422 带 `issues`）、`POST /api/assets/model/upload`（multipart GLB + `target_axis`、`target_metres`）、`POST /api/assets/model/plan`（`{description}` → 参数化规格，不入库）、`POST /api/assets/model/image3d`（后台任务）、`GET /api/assets?kind=model`、`GET /api/assets/{id}/turntable`；`GET /api/mesh/status`、`GET /api/mesh/tasks[/{id}]`；`GET /api/jobs/{id}/previs`（规划和每个镜头的报告、静帧、俯视图、片段、状态）、`POST /api/jobs/{id}/previs/{段id}/render`（只重渲这一个镜头）、`PUT /api/jobs/{id}/previs/{段id}`（`{shot}` 换一个镜头，返回新的检查报告）。工作流节点：`asset.build`、`asset.image3d`、`agent.previs_plan`、`previs.render`，端口类型 `model`（素材 id）；模板 `wf_previs_explainer`「3D 白模预演讲解视频」。页面：素材库「3D 模型」标签（转台缩略图、查看器、新建 3D 资产）、作品页「镜头」标签、工作台渲染方式「3D 白模预演」。

`music` 取 `GET /api/music` 返回的键：`synth`、`none`、`ai`（YuE2 按主题生成），以及已下载的曲库曲目（如 `guqin`）。`music` 为 `ai` 时，任务的 `job.json` 里会有 `music_style`、`music_file`（或 `music_fallback`）和 `music_source`。

分镜接口的格式：Opus 返回 `{"scenes": [...], "music_style": "..."}`；旧的纯数组格式仍然接受。

视频页的接口：`GET /api/video/status`，`POST /api/videos`（`prompt`、`aspect`=`16:9`/`9:16`、`seed`），`GET /api/videos`、`GET /api/videos/{id}`、`GET /api/videos/{id}/0.mp4`，存在 `data/videos/`。音乐页的接口：`GET /api/music/status`，`POST /api/musics`（`style`、`lyrics`、`cot`=`full`/`off`、`seed`、可选 `arrangement`），`GET /api/musics`、`GET /api/musics/{id}`、`GET /api/musics/{id}/0.flac`（超过 40 MB 时是 `0.mp3`）和 `score.abc`，存在 `data/music/`。

图像页用的接口：`GET /api/image/status`（端点状态），`POST /api/images`（`prompt`、`ratio`、`mode`=`t2i`/`rgba`、`seed`、`n`），`GET /api/images`、`GET /api/images/{id}`、`GET /api/images/{id}/0.png`。图片存在 `data/images/`。

数字人页的接口：`GET /api/avatar/status`（GPU 状态，另带 `default_model`、`render_s_per_s`、`cold_min`、`usd_per_hour`），`GET /api/avatars/options`（模型、声音、场景、上限），`GET /api/avatars/estimate`（`script` 或 `seconds`、`model`、`size`、`fast`），`POST /api/avatars`（multipart 或 JSON：人像只选一个来源 `portrait` 文件 / `portrait_asset_id` / `image_id`+`image_index` / `ref_video` / `ref_video_asset_id`；声音只选一个 `script`+`voice` / `audio` / `audio_asset_id`；另有 `scene`、`prompt`、`model`（空 = 默认）、`size`=`480`/`720`、`fast`、`seed`、`title`），`GET /api/avatars`、`GET /api/avatars/{id}`、`GET /api/avatars/{id}/video.mp4`（还有 `poster.jpg`、`portrait.png`、`audio.wav`），`DELETE /api/avatars/{id}`。记录存在 `data/avatars/`，也会出现在任务中心。

工作流节点：`tts.polly`（文本 → wav，参数 `voice`）和 `avatar.infinitetalk`（`audio` + `portrait` 或 `ref_video` → 视频，参数 `model`、`prompt`、`size`、`fast`、`seed`，runner `gpu:avatar`）。模板 `wf_product_pitch`「商品口播（数字人）」：商品介绍 → Agent 写 30–60 秒口播稿 → 人工审核 → Polly → 人像（默认 Qwen-Image 生成 9:16，可换成 `input.asset` 用素材库人像）→ 数字人 → 人工审核 → 保存。两个审核都可以在任务中心批准。

工作流的接口：`GET /api/workflows/nodes`（节点声明）、`GET /api/workflows/templates`、`GET/POST /api/workflows`（保存的工作流，`data/workflows/`）、`POST /api/workflows/validate`、`POST /api/workflows/generate`（`prompt`）、`POST /api/workflows/edit`（`workflow`、`instruction`）、`POST /api/wf_runs`（`workflow`）、`GET /api/wf_runs[/{id}]`、`POST /api/wf_runs/{id}/review`（`node_id`、`decision`=`approve`/`reject`、`note`，有候选时批准要带 `choice`）、`POST /api/wf_runs/{id}/retry`（`node_id`）、`GET /api/wf_runs/{id}/file`。运行记录在 `data/wf_runs/`，节点缓存在 `data/wf_cache/`。完整说明见 [WORKFLOW.md](WORKFLOW.md)。

`scripts/run_example.py examples/<名字>` 读取该目录的 `prompt.json` 提交任务，等它完成后把分镜、绘制代码、字幕、成片和日志复制到 `examples/<名字>/output/`。目录里有 `places.json` 时，它会先用 `song_map.py` 生成北宋地图作为背景。

## 示例

**实测：AI 插图 + AI 视频镜头 + AI 音乐（2026-11-04）。** 主题「西湖为什么被称为人间天堂：苏堤、白堤和西湖十景」，约 60 秒、16:9、逐字字幕、插图 1、镜头 1、音乐 AI，三个 GPU 都从 0 冷启动。成片 60.65 秒，总用时 18.5 分钟（1111 秒）。

| 步骤 | 开始（秒） | 用时（秒） | 备注 |
|---|---|---|---|
| 写分镜 | 0 | 21 | 6 段；镜头给了第 2 段「山水与城市相依」，插图给了第 3 段「苏堤」；`music_style`「Gentle traditional Chinese instrumental with guzheng and bamboo flute, slow tempo, serene and elegant mood, ambient, no drums, instrumental, no vocals」 |
| 插图 | 21 | 474 | Spot g7.2xlarge，us-east-1a |
| 视频镜头 | 21 | 704 | Spot g7e.4xlarge，ap-south-1b；06:40:45 开机，06:50:33 拿到片（冷启动约 11.6 分钟） |
| AI 音乐 | 21 | 约 330 | 按需 g5.4xlarge，us-east-1a；第一次就是 100 秒纯音乐，faster-whisper 转写为空 |
| 配音 | 21 | 2 | |
| 写绘制代码 | 23 | 757 | 大部分时间在等视频镜头 |
| 混音、字幕、渲染、合成 | 780 | 331 | 渲染 1820 帧 282 秒 |

三个 GPU 在写完分镜后 1 分钟内同时开机，冷启动全部和写绘制代码重叠；瓶颈是视频的冷启动。

镜头段：航拍西湖，湖面、长堤、石拱桥、山和村落，晨光；正放再倒放循环到 10 秒。上面是半透明暗色圆角衬底，标题「山水与城市相依」和简图（西湖、四周的山、杭州城）在衬底上，读得清楚。30% 和 70% 两个时刻的画面不同（镜头的 JPEG 帧之间平均像素差 6–31）。

混音：AI 音乐音量系数 0.8 时，只有音乐的片段 RMS 约 −28 dB，和旁白（−24 dB）太接近，改成 0.35。0.35 时只有音乐的片段约 −36 dB，旁白说话时约 −23 dB，结尾 3 秒淡出到 −49 dB。

| 示例 | 画幅 | 时长 |
|---|---|---|
| [LLM 推理的 Prefill 与 Decode](../examples/llm-prefill-decode/) | 竖屏 | 100.5 秒 |
| [苏轼一生停留的 8 个地方](../examples/sushi-8-places/) | 横屏，北宋地图背景 | 135.6 秒 |
| [LLM 推理的 Prefill 和 Decode（Canvas sub-agent 流程）](../examples/canvas-agents-prefill-decode/) | 横屏，样张经人工确认 | 58.6 秒 |

## 运行

依赖和基础版 skill 相同（完整的静态 ffmpeg、Python venv、Polly 和 Bedrock 的 AWS 权限），另外需要 Node 22 和 venv 里的 `fastapi`、`uvicorn`、`python-multipart`（素材库上传）；跑测试还要 `pytest`、`httpx`。

曲库里的录音不放进仓库，第一次使用前运行 `scripts/fetch_music.sh` 下载到 `~/.cache/explainer-video/music/`。没下载的曲目不会出现在「音乐」选项里。

```bash
scripts/studio.sh start    # 首次会构建前端；打开 http://127.0.0.1:8765
scripts/studio.sh status
scripts/studio.sh stop
```

环境变量（都有默认值）：

| 变量 | 默认 | 作用 |
|---|---|---|
| `PORT` | `8765` | 服务端口 |
| `EVP_TOOLS` | `~/.cache/explainer-video` | ffmpeg、venv 所在目录 |
| `EVP_PYTHON` | `$EVP_TOOLS/venv/bin/python` | 运行 skill 脚本的 Python |
| `EVP_DATA` | `data/` | 任务和作品存放目录（已在 `.gitignore`） |

前端开发：`cd web && npm run dev`，打开 `http://127.0.0.1:5173`，`/api` 会转发到 8765。

## 目录

| 路径 | 内容 |
|---|---|
| `server/app/main.py` | HTTP 接口：`/api/jobs` 的创建、列表、详情、删除，作品文件下载，前端页面 |
| `server/app/pipeline.py` | 按步骤运行一个任务，状态写在 `data/jobs/<id>/job.json` |
| `server/app/llm.py` | 调用 Opus 5.5 写分镜和每一段的绘制代码 |
| `server/app/image.py`、`video.py`、`music.py`、`avatar.py` | 四个 GPU 模块的客户端（`status()`、`generate()`），共用 `gpu_client.py` 和 `gpu_ec2.py` |
| `server/app/avatar_api.py`、`avatar_node.py` | 数字人页的接口和生成记录；`tts.polly`、`avatar.infinitetalk` 两个工作流节点 |
| `server/app/images.py`、`media.py` | 图像页、视频页、音乐页的生成记录 |
| `server/app/previs/` | 3D 白模预演：`plan.py` 规划、`assets_build.py` 资产构建、`shots.py` 镜头编译和渲染、`job.py` 任务里的 previs 步骤、`js/` Node 命令行（`core/` 表达式和骨架、`asset/`、`shot/`） |
| `server/app/site/` | 3D 网站：`assets.py` 模型、`plan.py` 规划、`runtime/` + `page.py` 运行时和截图、`design.py` / `workers.py` / `review.py` 设计和 sub-agent、`presets/` 风格预置、`evaluate.py` 评估和许可证页、`pipeline.py` / `api.py` / `deploy.py` / `record.py` |
| `server/app/workflows/` | 工作流：`nodes.py` 节点库、`validate.py` 校验、`engine.py` 编排器（缓存、审核、重跑）、`agent.py` Agent 生成和改图、`store.py` 保存、`templates/` 模板 |
| `server/tests/` | 校验和缓存键的单元测试（pytest，不调 GPU） |
| `web/` | React + Vite 前端 |
| `scripts/studio.sh` | 启动、停止、查看状态 |
