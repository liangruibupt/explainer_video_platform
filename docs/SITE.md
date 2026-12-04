# 3D 网站：电影感滚动叙事网站生成

一个主题 + 可选的 3D 模型 → 一个可以直接打开的静态网站：每一节一个镜头和一段文案，滚动时相机在场景和模型之间运动，可以有部件标注、参数表、对比和时间线，文案里的数字带出处。接口约定见 [SITE_CONTRACT.md](SITE_CONTRACT.md)，代码在 `server/app/site/`，工作室页面是 `/site`（[STUDIO.md](STUDIO.md#3d-网站site)）。

## 能做什么

- **任意主题**：代码、提示词和风格预置里没有任何具体主题、行业或模型的写死内容，主题相关的一切都来自规划（plan）、设计约定（theme）、预置和资产。验收用的三个题目只是测试（见[验收用例](#验收用例)），集成步骤会 grep 检查代码里没有它们的专门内容。
- **任意模型，或者没有模型**：Sketchfab 上 CC 许可的模型、素材库里的 GLB、上传的 GLB；图生 3D 只做配角和道具。没有模型时只用程序化场景（地形、网格、粒子、天际线等）。
- **网站类型**（`site_type`）：

| 类型 | 适合 | 镜头和节型 |
|---|---|---|
| `showcase` | 产品、装备、车辆、设备 | 一个或几个主角模型，部件标注、参数表、多模型对比 |
| `story` | 科普、历史、原理 | 场景随章节变化，模型是道具，文字是主线 |
| `place` | 建筑、空间、地点 | 相机穿行一个大场景 |
| `brand` | 品牌、作品集首页 | 抽象几何、粒子、程序化场景，可以没有模型 |
| `auto`（默认） | — | 规划时按主题选 |

类型只影响规划和设计的提示词（给不同的节型和镜头建议），运行时不区分。

第一版的边界：单页、4–10 节、纯静态；不做多页面、登录、在线编辑器、后端交互。

## 流程

```mermaid
flowchart TD
  IN[主题、brief、网站类型、风格预置、模型列表] --> RS[research<br/>AgentCore Web Search，事实带出处]
  RS --> PL[plan<br/>Opus 写 SitePlan，validate_plan，最多修 1 轮]
  IN --> AS[assets<br/>导入、许可证、真实尺寸、减面压缩]
  PL --> DS
  AS --> DS[design<br/>theme.json + 样板节，截图自查 ≤ 2 轮]
  DS --> SR{sample_review<br/>可选人工确认}
  SR -->|带意见重做，最多 3 次| DS
  SR -->|通过| SE[sections<br/>sub-agent 并行，每个 1–2 节<br/>写 → 检查 → 截图 → 自查 → 改]
  SE --> RV[review<br/>各节截图 + 性能预算，一次视觉调用<br/>error 交回原 sub-agent 改 1 轮]
  RV --> PK[package<br/>dist/：index.html + assets/ + credits.html]
  PK --> EV[evaluate<br/>eval/report.json + report.md]
  EV --> RC[record 可选<br/>__seek 逐帧 → MP4]
  EV --> DP[deploy 可选，人工按钮<br/>S3 + CloudFront]
```

plan 和 assets 并行：plan 只需要模型的包围盒和部件列表。所有 Opus 调用都经 `app.llm`（`ask` / `ask_images` / `converse_tools`），测试里全部 mock。

## 步骤

作品页按这些名字显示步骤（`server/app/site/pipeline.py` 的 `STEPS`）：

| key | 名称 | 做法 |
|---|---|---|
| `research` | 理解需求 + 联网检索 | 复用 Canvas 的 `app.canvas.research`：Opus 写检索词，AgentCore Web Search 检索，只留检索结果里写明的事实（带来源） |
| `plan` | Opus 5.5 规划网站（节、镜头、文案） | 一次 Opus 调用写 `plan.json`（[规划格式](#规划-plan)），`normalise` 去掉不存在的事实和资产 id、把 kind 和 ease 映射到允许的值；`validate_plan` 有问题时带着问题修一次；最后兜底：截短超长文案，把进了模型包围盒的相机点沿包围盒中心方向推出去。仍有问题写进 `plan_problems.json`，任务继续 |
| `assets` | 导入与优化模型（真实尺寸、减面压缩） | 和 plan 并行（测试用 barrier 证明确实并行）。见[模型](#模型) |
| `design` | 样张与设计约定 | 写 `theme.json` 和一节样板 `sections/<id>.js`；样板由代码挑信息最多的节（不是 hero / outro，不是第一节或最后一节）。截图 5 个 p 值 + 一次视觉检查，最多 2 轮，第一轮没有 error 就结束 |
| `sample_review` | 人工确认样张 | 只在勾选时运行：任务停在「等待确认」，可以通过或带意见重做（最多 3 次），意见优先级最高 |
| `sections` | sub-agent 并行写各节 | 相邻两节一组（太重或剩一节时单独一组），每组一个 sub-agent，工具是 `check_section`、`render_stills`（每次最多 5 个 p）、`submit`。记录在 `agents/g<k>.json` |
| `review` | 统一检查 | 各节截图拼成总览图 + 性能数字，一次视觉调用；issue 类型在 Canvas 的基础上加 `camera_clip`、`model_offscreen`、`hotspot_misplaced`、`text_over_model`、`perf`。有 error 的节交回原 sub-agent 改 1 轮，再检查一次，每节留 error 少的版本 |
| `package` | 打包静态网站 | `build_page` 生成 `dist/index.html`，拷贝运行时和 `web.glb`；缺的节用内置标题节兜底 |
| `evaluate` | 评估测试 | 见[评估](#评估)，同时写 `dist/credits.html`。评估没通过时网站仍是「完成」状态 |
| `record` | 滚动录屏 MP4 | 只在勾选时运行，见[录屏](#录屏) |

服务重启时，排队、运行中、等待确认的任务，以及还在跑的录屏和部署，标成失败（和讲解视频一样）。

## 任务目录

`data/sites/<id>/`（`data/` 在 gitignore 里）：

| 文件 | 内容 |
|---|---|
| `job.json` | 步骤、状态、备注，结构和讲解视频的任务一样；另有 `site_type`、`style_preset`、`preset_id`、`local_only`、`eval`、`deploy` |
| `research/` | 检索词、检索结果、`facts.json` |
| `plan.json`、`plan_problems.json` | 规划；修完仍有的问题 |
| `theme.json` | 设计约定（配色、字体、字号、mood、后期、文案栏位置） |
| `design/` | 样板节的截图和 `sample.json`（视觉检查结果） |
| `sections/<id>.js` | 每一节的模块源码 |
| `agents/g<k>.json` | 每个 sub-agent 的记录（负责的节、轮数、每节的三角形和 draw call） |
| `review/` | 统一检查的总览图和结果 |
| `stills/` | 截图 |
| `dist/` | 最终网站：`index.html`、`sections/<id>.js`、运行时、vendored three、`web.glb`、`credits.html` |
| `eval/report.json`、`eval/report.md` | 评估报告 |
| `record.mp4`、`record_errors.json` | 录屏 |
| `deploy.json` | 部署结果 |
| `pipeline.log` | 运行日志 |

模型不在任务目录里，在共用的 `data/sites/_assets/<asset_id>/`（见下一节）。

## 模型

代码在 `server/app/site/assets.py`，GLB 处理是 Node 脚本 `infra/site/glb_tool.mjs`（`@gltf-transform/core`、`extensions`、`functions` 4.5.1，`meshoptimizer` 1.3.0，`sharp` 0.35.6，钉在 `infra/site/packages.txt`，`infra/site/setup.sh` 装到 `~/.cache/explainer-video/site-node`）。

### 来源

| 来源 | 怎么导入 | 许可证 |
|---|---|---|
| Sketchfab | 粘贴模型链接：先读 `/v3/models/<uid>` 显示名称、作者、面数和许可证卡片，确认后用 Download API 下载 | 见下表 |
| 素材库 GLB | 从 `app.assets` 选（只读调用） | 素材自己的许可证；没有写的当作用户自己的素材 |
| 上传 GLB | 上传时填名称、作者、许可证和真实尺寸 | 同上 |
| 图生 3D | `app.mesh`，只做配角和道具 | 同上 |

Sketchfab 许可证规则（`check_license`）：

| 许可证 | 导入 | 部署（`deploy_ok`） | 原因 |
|---|---|---|---|
| CC Attribution、CC0、CC Attribution-ShareAlike | 允许 | 允许 | 署名写进 `attribution` 和许可证页，注明「已修改（减面、压缩）」 |
| Free Standard、Standard、Editorial | 允许 | 不允许 | 只能本地预览，部署时被拦 |
| NonCommercial、NoDerivs | 拒绝 | — | 减面压缩算改作 |

Sketchfab API token 按顺序读：设置 `sketchfab.token` → 环境变量 `SKETCHFAB_TOKEN` → `~/.env`。代码绝不打印、记日志或提交它；导入出错时错误信息里不带 token。

没有许可证的素材库 / 上传 / 图生 3D 资产，在用户确认是自己的素材之前 `deploy_ok` 为 false：模型选择里有「确认我有权使用」复选框，存成 `asset.json` 的 `owner_confirmed`（集成步骤加入）。<!-- TODO(acceptance): 确认 owner_confirmed 的接口字段名和界面文字 -->

### 资产记录

`data/sites/_assets/<asset_id>/`：`asset.json`、`raw.glb`（原文件）、`web.glb`（网页用）、`thumb.jpg`，可选 `turntable.mp4`。GLB 都不进 git。`asset.json` 的字段见 [SITE_CONTRACT.md](SITE_CONTRACT.md) 第 3.2 节，另有 `license_short`、`license_note`、`scale`、`budget_tris`、`size_note`、`source_up`、`source_forward`、`parts[].size_m`、`parts[].triangles`、`web.max_texture`。

### 优化

`optimize(asset_id, budget_tris)` 生成 `web.glb`：

1. spec-gloss 材质转 metal-rough。
2. 坐标轴归一成 +Y 朝上、+Z 朝前（原始方向记在 `source_up` / `source_forward`）。
3. 按真实尺寸等比缩放，底面落在 y=0，XZ 居中。整个模型挂在一个根节点 `asset_root` 下，部件的包围盒是场景坐标（米）。
4. dedup、prune、weld，再用 meshoptimizer 多轮减面到预算：主角 15 万、配角 3 万三角形。实测停在预算以下（15 万预算时约 12.4 万）。
5. 贴图最长边限制在 2048 px，转 WebP（这台机器没有 `toktx`，所以不用 KTX2）。
6. 节点名去重，提取部件，meshopt 压缩（`EXT_meshopt_compression`、`EXT_texture_webp`、`KHR_mesh_quantization`）。

### 真实尺寸

`real_size_m = {axis: length|height|width|diameter, value}` 来自检索到的事实或用户填写；`set_real_size(asset_id, {...})` 改尺寸后重建 `web.glb`，不用重新下载。没有尺寸时保持原尺寸，`size_note` 写明。

### 部件和标注

部件先从节点名和包围盒提取前 30 个（名字、中心、包围盒、尺寸、三角形数），plan 用它们放标注。Sketchfab 导出的节点大多叫 `Object_N`、材质是 UUID，名字没有意义，部件往往是按材质切的大块而不是真实零件。所以集成步骤加了 `assets.label_parts(asset_id)`：用运行时从 4–6 个角度渲染带贴图的静帧，一次 Opus 视觉调用返回有名字的区域 `[{name, center_m, bbox_m}]`，以 `source: "vision"` 合并进 `parts`，plan 用它们放标注。提示词是通用的，不针对任何一类模型。<!-- TODO(acceptance): label_parts 实测：每个模型的角度数、返回的部件名、用时和成本 -->

缩略图 `thumb.jpg`：资产部分复用 3D 预演的转台渲染，它的加载器不支持 meshopt，所以是不带贴图的白模；集成步骤改成用运行时渲染带贴图的静帧，转台视频变成可选。<!-- TODO(acceptance): 确认 thumb.jpg 已换成带贴图的运行时静帧 -->

## 规划（plan）

代码在 `server/app/site/plan.py`。`write_plan(topic, brief, assets, facts, *, sections=6, language="中文", site_type="auto", moods=None, effort=None, repair=True)` 写 `plan.json`，`validate_plan(plan, assets, *, facts=None, moods=None)` 返回问题列表。格式简述（完整见 [SITE_CONTRACT.md](SITE_CONTRACT.md) 第 4 节）：

- 顶层：`title`、`subtitle`、`language`、`site_type`、`facts`（引用到的事实）、`scene`、`sections`。
- `scene`：`world`（studio / outdoor / interior / abstract / space）、`scale_m`、`procedural`（运行时 kit 提供的程序化元素）、`placements: [{asset, pos, rot_y, scale?}]`（多个模型怎么摆；没有就站在原点）。
- 每节：`id`、`kind`（hero / feature / parts / specs / compare / timeline / chapter / gallery / quote / outro）、`heading`、`body`（≤ 120 字）、`facts`、`assets`、`camera.keys`（`p`、`pos`、`target`、`fov`）+ `ease`、`hotspots`（`asset`、`part`、`label`、`text` ≤ 40 字、`at`）、`specs`（每行带 fact id）、`mood`、`notes`（给写节的 sub-agent 看的镜头说明）、可选 `length`（这一节占几屏，默认 1.6）。
- 单位是米，原点是场景中心（有主角时是主角底面中心）；`p` 是本节的滚动进度 0..1。
- 数字必须来自事实（带 fact id）或标「约」。

`validate_plan` 检查：节数 4–10、hero 在最前 outro 在最后；kind、site_type、world、ease 的枚举；相机至少 2 个关键帧、`p` 从 0 递增到 1、fov 12–75；target 在 `scale_m` 内；相机不进入任何模型包围盒加 0.3 m（每个关键帧和关键帧之间每段 24 个点，按摆放和旋转后的包围盒算）；摆放的模型不重叠；hotspot 的资产在本节里、部件存在；fact id 存在；没有出处的数字标了「约」；各处文案长度。允许的 ease：`linear`、`easeInOutCubic`、`easeOutCubic`、`easeInCubic`、`easeInOutSine`、`easeOutQuart`、`easeInOutQuart`。

校验器查不出的问题，例如标注挂在不相干的部件上（规划的实测里出现过一次），留给写节的 sub-agent 和统一检查。

## 运行时

代码在 `server/app/site/runtime/`，不需要构建：ES modules + importmap。

- **three 0.178.0**（和 3D 预演同版本）及用到的 examples（GLTFLoader、MeshoptDecoder、KTX2Loader、RoomEnvironment、EffectComposer、UnrealBloomPass、BokehPass、CSS2DRenderer）**vendored** 在 `runtime/vendor/three/`，带 MIT `LICENSE`、`VENDORED.md`（文件清单）和版本号。`vendor/update_vendor.py` 重新拷贝，只接受 0.178.0。网站不依赖任何 CDN。
- **滚动自己实现**（不 vendor GSAP，避开许可证问题）：每节占 `100vh × section.length`，`p` 是本节进度。
- **`window.__seek(globalP)`**：直接设置滚动进度并同步渲染一帧，截图和录屏都用它，不依赖 rAF 节奏。每次调用都重新进入这一节（重置模型姿态和高亮、设置可见性、套用 mood 和后期默认值、填文字），所以一帧只取决于 p，和之前显示过什么无关。
- **相机**：每节 `update` 之前先套用规划的相机关键帧；没有关键帧时自动框住本节的模型。
- **出错兜底**：一节的模块加载、setup 或 update 出错时换成内置标题节（`fallback.js`），错误记在 `window.__errors`。
- 模板 `index.html` 的占位符：`__TITLE__`、`__THEME__`、`__PLAN__`、`__SECTIONS__`（节 id → 模块 URL）、`__ASSETS__`、`__NOSCRIPT__`。

### section 模块和 kit

每一节是一个 ES module：`setup(ctx)` 建对象（只建一次）、`update(ctx, p)` 只依赖 p、`teardown(ctx)` 隐藏。`ctx` 里有 `THREE`、`scene`、`camera`、`renderer`、`kit`、`theme`、`plan`、`section`、`assets`、`dom`、`group`（本节自己的对象，离开时隐藏）、`stage`、`world`。

`check_section(src)` 静态检查（`node --check` + 禁用 API）：不能用 `fetch` / 网络、`Math.random`、`Date`、`setTimeout` / `setInterval`、`requestAnimationFrame`、`window`、`import` 语句，不能改 `renderer` 设置、不能加载新模型；一切经 `ctx` 拿。

kit（`kit.js` 的 `makeKit(ctx)`，函数清单是 `page.KIT_API`，写进 sub-agent 的提示词）：`camPath`、`lookAt`、`ease`、`reveal`、`mood`、`lightRig`、`envMap`、`fog`、`ground`、`sky`、`bloom`、`dof`（BokehPass，要多渲染一遍场景，默认关）、`hotspot(part, label, text)`（part 可以是部件名、`{asset, part}` 或 `[x, y, z]`）、`partWorldPos`、`bounds`、`highlight`、`explode`、`textIn`、`specTable`、`rand(seed)`，程序化元素 `terrain`、`grid`、`particles`、`skyline`、`make({kind, ...})`，以及 `clamp` / `lerp`。都只依赖参数和 p。

### 截图

`render_stills(site_dir, shots, out_dir, w=1600, h=900)`：Playwright Chromium，`--use-angle=swiftshader --enable-unsafe-swiftshader`（这台机器没有 GPU，和 3D 预演一样用软件 WebGL）。`dist/` 经 Playwright 的请求路由提供，不开端口；站外请求一律拦下并报告。截图模式关掉 CSS 过渡。每张图返回 console 和页面错误，以及两份 `renderer.info`：场景这一遍（含阴影）的 `calls`、三角形、点和线，和整帧（含后期）的 `frame_calls`。

实测（运行时的 4 节演示站，1600×900）：着色器编译过以后一张约 1–1.4 秒；每种新外观的第一张 3–5.5 秒（编译着色器）；10 张共 22.6 秒，页面加载 0.65 秒。

## 设计、sub-agent 和统一检查

代码在 `server/app/site/design.py`、`workers.py`、`review.py`。

- **设计约定** `theme.json`：`palette`（bg、ink、dim、accent、accent2）、`font`、`type`（rem）、`moods`（每个 mood 的 light、env、fog、ground、sky）、`mood_default`、`post`（bloom、dof、grain、vignette）、`layout`（文案栏在 left / right / center）、`hotspot_style`、`notes`。plan 先于 design 运行，所以 plan 起 mood 名，design 给每个名字补上参数。mood 和后期参数的格式以运行时 `kit.js` 为准（集成步骤统一了两边的格式，写进接口约定）。<!-- TODO(acceptance): 统一后的 mood 参数格式链接到 SITE_CONTRACT 对应小节 -->
- **样板节**：在预置（或自动选的预置）上写 `theme.json` 和样板节，截图 5 个 p 值，一次视觉检查，最多 2 轮。
- **sub-agent**：`SectionWorker` 继承 Canvas 精细模式的 `app.canvas.workers.SceneWorker`（导入，不复制），复用笔记、消息管理、图片裁剪、最佳版本、轮数和报告。提示词写明 `check_section` 的规则（不能用 `window`、`import`，一切经 `ctx`）和 kit 函数清单。
- **统一检查**：复用 `app.canvas.review` 的分组、总览图和重试，另加上面的 5 种 issue；`perf` 按 40 万三角形 / 每帧 300 draw call 的预算判断，用场景的 `calls`（含阴影），`frame_calls` 单独报告。

## 风格预置

`server/app/site/presets/<id>.json`，格式同 `theme.json` 加 `name`、`summary`、`best_for` 和 `source`。和主题无关，可以套到任何主题上；界面上选一个或「自动」（`presets.resolve` 按规划挑）。

| id | 名称 | 样子 | 适合 |
|---|---|---|---|
| `dark-showroom` | 暗场展厅 | 近黑展厅、一盏硬主光加冷色轮廓光，主角从暗处被光勾出来；镜头慢绕和推近，部件标注是细线小卡片 | showcase、产品、车辆、设备 |
| `studio-white` | 白色影棚 | 无缝白色影棚、大面积柔光、浅灰接地阴影；正视为主的稳定机位 | showcase、产品、品牌、参数 |
| `golden-hour` | 户外黄昏 | 低角度暖色夕阳、长影子、远处大气雾和渐变天空；镜头在开阔场景里穿行 | place、story、户外 |
| `blueprint` | 工程蓝图 | 蓝图蓝底 + 白色网格地面，模型可叠线框，黄色尺寸线、青色只标流向；平光、正交感机位 | showcase、story、结构和原理 |
| `night-neon` | 夜景霓虹 | 深夜蓝黑、品红和青色霓虹勾边、湿润反光地面和轻雾，发光只在几个节拍点 | brand、place、科技、城市 |
| `minimal-editorial` | 极简杂志 | 米白纸色、大号衬线标题配黑体正文、一个结构色；3D 只占画面一侧、慢速，像杂志配图 | story、brand、作品集 |

来源：awesome-opus5-5-videos 里的 Three.js 条目（@YouWareAI、@mdaman010、@pagustafsson、@alexalbert__、@heyiamnick、@Gdgtify）和 [video-shotcraft](https://github.com/Vincentwei1021/video-shotcraft) 的美学规则（R1、R3、R4、Q3、Q4、Q6、Q7、Q11）；描述是我们自己提炼的，每个预置的 `source` 字段写明出处。

## 评估

代码在 `server/app/site/evaluate.py`：`evaluate(site_dir, ...)` 写 `eval/report.json`、`eval/report.md`（中文表格）和 `dist/credits.html`，返回 `{passed, deployable, local_only, failed, soft_failed, skipped, checks, credits}`。某一项检查自己出错时记在这一项上，报告照常写。截图每节 3 张（p = 0.15、0.5、0.85）。

| 检查 | 类别 | 预算 / 规则 |
|---|---|---|
| JS 错误 | 必须 | 页面错误一律算；console 只算 `error` |
| 截图 | 必须 | 每节都有截图，且不是空白（缩到 320 px 宽后灰度方差 > 25） |
| 大小 | 必须 | `dist/` ≤ 40 MB；首屏要下载的 ≤ 15 MB（从 `index.html` 递归找到的文件，加上所有模型和贴图，因为运行时会预加载全部资产） |
| 三角形 | 必须 | 最重的一帧和所用资产 `web.triangles` 之和都 ≤ 40 万 |
| draw call | 必须 | 每帧 ≤ 300（场景 `calls`，含阴影） |
| 部署许可 | 必须 | 用到的资产都 `deploy_ok`；任务标成仅本地时这一项通过，但 `deployable: false` |
| 相机穿模 | 建议 | 每节沿相机路径采样 60 个点，不进任何模型包围盒加 0.3 m |
| 标注 | 建议 | 部件中心按 `hotspot.at` 时的相机投影：在画面内、在相机前、不压文案栏 |
| 文案长度 | 建议 | 标题 ≤ 40、正文 ≤ 120、标注 ≤ 40 字 |
| 数字出处 | 建议 | 每个数字有带 `source_url` 的 fact id，或前面有「约」；型号（字母 + 数字）不算 |
| 视觉检查 | 可选 | `vision=True` 时一次 `ask_images` 看标注有没有压住文案 |

用户选的模型里有 `deploy_ok: false` 的，任务自动标成仅本地（`local_only`）。

## 许可证页

`dist/credits.html`，`index.html` 链接到它，它也链接回首页。每个模型一行：名称和链接、作者和主页、许可证和许可证链接、「已修改」说明（原始 → 网页三角形数、压缩和贴图格式）、署名行；另列 three.js 的 MIT 许可证。所有值都做 HTML 转义。没有模型时写明没有用第三方模型。

## 预览

工作室的 `GET /sites/{id}/{path}` 只读 `dist/`，作品页用 iframe 嵌进来。路径校验严格：不允许 `..`（包括编码过的）、反斜杠、空字节、隐藏文件、指到 `dist/` 外面的符号链接，只提供列出的文件类型。

## 部署

代码在 `server/app/site/deploy.py`，只在作品页点「部署」按钮（浏览器先弹确认，接口要 `confirm: true`）时运行。

- 部署前检查，任何一条不满足就拒绝，并且不调用任何 AWS 接口：所有资产 `deploy_ok`、网站已完成、`dist/` 存在。有许可证限制时按钮是灰的，并显示原因。
- 第一次部署创建私有桶 `evp-sites-<账号>-us-east-1`（屏蔽公开访问、服务端加密）、一个 OAC、一个 CloudFront 分发服务所有站点，桶策略只允许这个分发的 ARN。
- 之后只上传 `dist/` 到 `<id>/` 前缀（带 content type），删除这个前缀下多余的文件，做一次 `/<id>/*` 的 invalidation。
- 地址是 `https://<分发域名>/<id>/index.html`（CloudFront 不会给子路径补 `index.html`；要 `/<id>/` 需要加一个 viewer-request 函数）。
- 测试用假的 boto3 客户端（venv 里没有 moto）；验收**没有**真实创建 AWS 资源，真实部署等 Liang 确认。删除网站不会删 S3 上的文件。

## 录屏

`server/app/site/record.py`：Chromium（SwiftShader）里按帧调用 `__seek`，截图经管道交给 FFmpeg，生成 1920×1080、30 fps 的 `record.mp4`；Playwright 直接提供 `dist/`，不开端口、不联网。可以勾选「导入素材库」（`source.type = "site"`），作为讲解视频的素材。

实测：一个 2D canvas 演示页录 6 秒用了 65 秒，约每帧 0.36 秒，所以 30 秒至少 3 分钟；three.js 网站在 SwiftShader 下更慢。<!-- TODO(acceptance): three.js 网站真实录屏的用时（秒数、每帧耗时、MP4 大小） -->

## 在工作室里用

1. 打开「创作 → 3D 网站」（`/site`）。
2. 写主题和 brief（可选），选网站类型（默认「自动」）、节数（4–10，默认 6）和风格预置卡片（默认「自动」）。
3. 选模型：已导入的模型（主角 / 配角、许可证标记），或在标签页里粘贴 Sketchfab 链接（先看许可证卡片再导入）、从素材库选、上传 GLB。不选模型也可以。
4. 可选「样张需人工确认」和「录屏」，点开始。
5. 作品页（`/site/:id`）显示步骤；等待确认时看样张截图，通过或写意见重做。完成后看 iframe 预览、评估报告、许可证表（链接到 `credits.html`），可以录屏、下载，或点「部署」。

Sketchfab 导入要先配置 API token（设置里的 Sketchfab 卡片，界面上只显示掩码；或环境变量 `SKETCHFAB_TOKEN`）。

## 验收用例

能力是通用的，下面的用例只用来证明它在不同网站类型上都能用。代码、提示词和预置里没有这些用例的专门内容（测试夹具除外）。

| 用例 | 网站类型 | 模型 | 证明什么 |
|---|---|---|---|
| T1「中国 2000 年之后的主战陆军装备」，6–7 节 | showcase | 三个 Sketchfab CC BY 模型（作者 42manako）：ZTZ-99A（主角）、ZTL-11、直-10 | Sketchfab 导入、许可证与署名、大模型减面、部件标注、多模型对比 |
| T2「光合作用」，6 节 | story | 无 | 没有主角模型时只靠程序化场景也能成片 |
| T3「一家咖啡烘焙工作室的品牌首页」，5 节 | brand | 无 | 抽象 / 粒子场景、风格预置 |

三个用例都用风格预置「自动」，在各自的端口和数据目录上并行跑，不部署。

T1 三个模型的导入实测（不调 Bedrock，下载 + 优化约 2 分钟）：

| 资产 | 原始三角形 / 大小 | 网页版三角形 / 大小 | 包围盒（米） | 尺寸 | 部件 |
|---|---|---|---|---|---|
| `chinese-ztz-99a-42manako` | 245,907 / 27.1 MB | 123,859 / 4.79 MB | 3.57 × 4.72 × 11.0 | 长 11.0 m（系数 1.009） | 30 |
| `chinese-zlt-11-42manako` | 189,873 / 26.8 MB | 123,455 / 5.35 MB | 3.20 × 5.83 × 10.15 | 原尺寸（没有查到可信尺寸） | 30 |
| `changhe-z-10-42manako` | 9,424 / 1.57 MB | 9,424 / 0.23 MB | 10.9 × 3.77 × 14.15 | 长 14.15 m | 3 |

三个都是 CC Attribution，`deploy_ok: true`，最大贴图 1024 px。包围盒高度被天线撑到 4.7 m 和 5.8 m。

### 结果

<!-- TODO(acceptance): 三个用例的结果表：每步和总用时、Bedrock 成本（按用量计量）、选到的预置、退回标题节的节、统一检查 error 前 → 后、评估（必须项 / 建议项）、dist 大小和首屏大小、三角形和 draw call、许可证页 -->

<!-- TODO(acceptance): T1 各节 p=0.5 的总览图（内嵌图片，旁边写模型署名：by 42manako, CC BY 4.0, modified） -->

<!-- TODO(acceptance): T2 各节 p=0.5 的总览图（内嵌图片） -->

<!-- TODO(acceptance): T3 各节 p=0.5 的总览图（内嵌图片） -->

<!-- TODO(acceptance): T1 录屏（15 秒，或 6 秒片段）链接 -->

<!-- TODO(acceptance): 看图后修掉的问题和重跑的结果 -->

## 各部分的实测

各部分开发时的单独实测（不是端到端验收）：

| 部分 | 做了什么 | 用时 | Bedrock |
|---|---|---|---|
| 规划 | showcase：两个模型、6 节，2 次检索 + 规划 + 1 次修复（第一稿 1 个问题：结尾正文有个没出处的数字），最终校验无问题 | 109 秒 | $0.42 |
| 规划 | story：「光合作用」、无模型、6 节，第一次就没有问题，12 条事实 | 45 秒 | $0.19 |
| 设计 + sub-agent | story 3 节，「自动」选到 `minimal-editorial`；样张 1 轮（0 error、4 warning），一个 sub-agent 写 2 节（5 轮、7 次工具调用，两节都通过）；每帧 3.6k / 15.4k 三角形、13 draw call | 5 分 22 秒 | $1.49 |
| 运行时 | 4 节演示站（标题兜底节、自定义模型节、纯程序化节、自动取景节），10 张截图，无错误 | 22.6 秒 | — |

设计实测里视觉检查的 warning 是对的：标注卡片带了底色（主题要求无底色）、粒子飘过参数表、一个六边形贴近右边缘；结尾节的树没有接地阴影，看起来有点悬空。

## 限制

- 单页、4–10 节、纯静态，没有后端交互。
- 这台机器没有 GPU：截图和录屏都是 SwiftShader 软件渲染，截图约 1–1.4 秒一张，录屏比实时慢很多；在用户的浏览器里是硬件 WebGL，性能数字以评估里的三角形和 draw call 为准。
- 运行时预加载全部模型，首屏大小 ≈ 所有模型之和，模型多时受 15 MB 首屏预算限制。
- 贴图只用 WebP（没有 KTX2 编码器）。
- 部件名来自节点名时没有意义（Sketchfab 常见），标注依赖视觉标注部件；校验器查不出标注挂错部件，靠 sub-agent 自查和统一检查。
- 景深（BokehPass）要多渲染一遍场景，默认关。
- 部署只写了代码和 mock 测试，还没有真实部署过；删除网站不删 S3 上的文件；地址要带 `index.html`。
- `build_page` 用硬链接把模型放进 `dist/`；重建 `web.glb` 时要写新文件再改名，不能原地改写，否则已有的 `dist/` 跟着变。
