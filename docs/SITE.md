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

没有许可证的素材库 / 上传 / 图生 3D 资产，在用户确认是自己的素材之前 `deploy_ok` 为 false：模型卡上有「我拥有这个模型的版权（勾选后才能部署）」复选框，调用 `POST /api/sites/assets/{aid}/owner`（`{"confirmed": true|false}`），存成 `asset.json` 的 `owner_confirmed`；模型接口返回 `owner_confirmed` 和 `needs_owner`。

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

部件先从节点名和包围盒提取前 30 个（名字、中心、包围盒、尺寸、三角形数），plan 用它们放标注。Sketchfab 导出的节点大多叫 `Object_N`、材质是 UUID，名字没有意义，部件往往是按材质切的大块而不是真实零件。所以集成步骤加了 `assets.label_parts(asset_id)`：用运行时从 4–6 个角度渲染带贴图的静帧，一次 Opus 视觉调用返回有名字的区域 `[{name, center_m, bbox_m}]`，以 `source: "vision"` 合并进 `parts`，plan 用它们放标注。提示词是通用的，不针对任何一类模型。

T1 实测（每个模型 6 个角度、一次视觉调用）：

| 资产 | 视觉标注部件数 | 部分部件名 |
|---|---|---|
| `chinese-ztz-99a-42manako` | 14 | hull、left-track、right-track、side-skirts、turret、main-gun、commander-sight、smoke-launchers |
| `chinese-zlt-11-42manako` | 13 | hull、turret、main-gun-barrel、wheel-axle-1-front … wheel-axle-4-rear、roof-machine-gun、smoke-grenade-launchers |
| `changhe-z-10-42manako` | 14 | main-rotor、fuselage、cockpit-canopy、nose-sensor-turret、nose-gun、stub-wings、weapon-pods、tail-boom |

每个模型单独的用时和成本没有记录；整个资产步骤（导入、优化、尺寸、三次视觉标注）95.4 秒、4 次调用、$0.25。

缩略图 `thumb.jpg`：资产部分复用 3D 预演的转台渲染，它的加载器不支持 meshopt，所以是不带贴图的白模；集成步骤改成用运行时渲染带贴图的静帧（`optimize(..., thumb=True)`，覆盖转台的白模帧；渲染失败时保留原来的缩略图），转台视频变成可选。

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

## 模型运动

网站里动的不只是相机，模型自己也动：车辆在地面上开，直升机在空中飞，炮塔转向，轮子和旋翼转。

### 规划里的 `motion`

每节可以有一个 `motion = {asset, kind, path: [{p, pos, yaw?}], yaw?, pitch?}`。`kind` 有四种：

| kind | 意思 | 写节时用的 kit 函数 |
|---|---|---|
| `drive` | 沿路径在地面上开（y = 0） | `drive` |
| `fly` | 沿路径在空中飞（路径中段 y > 0） | `fly` |
| `aim` | 原地，转动可动的上部（炮塔、头部）和俯仰部件（炮管、臂） | `aim` |
| `idle` | 原地，旋转部件和小幅待机动作 | `ambient`、`spinPart`、`rotorDisc` |

规划提示词要求：每一节里出现的车辆、机器、生物等模型都要有 `motion`，相机关键帧跟着运动的模型走，并且不进入它扫过的空间。`validate_plan` 检查 asset 在本节里、kind 合法；路径有 2 个以上的点，`p` 从 0 递增到 1，`yaw` 是数字（度，0 朝 +Z，省略时朝行进方向）；路径不出场景范围（`scale_m`）；沿路径采样，运动模型的包围盒和本节其他模型至少保持 0.5 m。代码在 `server/app/site/plan.py` 的 `motion_problems`。

### kit 里的运动函数

都只依赖参数和 p（函数清单在 `page.KIT_API`）：

- `drive(asset, path, p, {terrain, bob, dust})`：沿路径开，贴着可见地面（`groundAt`）起伏和倾斜，按模型高度轻微颠簸，扬尘，按行驶距离转动可动的轮子。
- `fly(asset, path, p, {hover, bank, spin})`：沿路径飞，转弯时侧倾，爬升时俯仰，低速时悬停晃动，转动可动的旋翼和螺旋桨。
- `aim(asset, {yaw, pitch})`：转动可动的 yaw 部件（炮塔），pitch 部件（炮管）挂在 yaw 部件上一起转；模型没有这些部件时什么都不做，返回 false。
- `spinPart(asset, name, turns)`：把一个可动部件绕它的轴转若干圈。
- `rotorDisc(asset, part, {rpm, t, ...})`：旋翼和机身连在一起拆不开时的替代品：在部件包围盒上画一个半透明、带运动模糊的旋转圆盘。
- `dust(asset, amount, phase, heading)`：模型底部后方的尘土，朝行进反方向拖尾；`drive` 自动调用。
- `muzzleFlash(asset, part, p, at, {dur})`：部件远端（炮口）的闪光和点光源，在 `p = at` 时最亮，跟着瞄准后的炮管。

### 常驻动画和可复现截图

旋翼、悬停、慢速转动这类「没有滚动也在动」的效果用 `kit.ambient(fn)` 注册（在 setup 里调用，返回取消注册的函数），或者由节模块导出 `ambient(ctx, t)`。运行时（`runtime/site.js`）对 `t` 有两种取法：

- **浏览时**：一个常驻循环在两次滚动之间用真实时间（秒）调用它们，用户停下不滚时旋翼也在转。
- **截图、录屏、`__seek`、以及系统设置了减少动态效果（`prefers-reduced-motion`）时**：`t = 全局进度 × 总时长`（每单位节长 2 秒），一帧只取决于 p，所以截图和录屏可以复现。

### 拆出可动部件

Sketchfab 模型通常是按材质切的几大块网格，轮子、炮塔并不是单独的节点。`assets.split_movable(asset_id)` 把它们拆出来：

1. 候选来自视觉标注的部件（`source: "vision"`），按通用规则分类：名字里有 rotor / propeller / wheel / axle 等的是 `spin`；turret / cupola / head 是 `yaw`；名字是 gun / barrel 且细长的是 `pitch`，挂在它碰到的 yaw 部件上；高处又平又薄、覆盖大半个模型的圆盘也当旋翼。hull、track、skirt、door 等永远不拆。
2. `infra/site/glb_tool.mjs split` 按每个部件的选择区域（旋翼是盘形带，轮子是圆柱，成对的轮子按 x 镜像）把三角形分进新节点 `mv_<name>`，节点原点就是转轴。原模型留作 `web.unsplit.glb`，再次拆分从它开始。
3. **质量门**：一个部件有超过 15% 的三角形跨过选择区域边界，或者拆出来的三角形太少，就判为粗糙，不拆、不列出，其余部件重拆一次（最多 3 轮）。看图后觉得不对的部件可以用 `reject` 或 `quality: "rough"` 手工否掉。结果写进 `asset.json` 的 `movable`（名字、类型、轴、转轴点、父部件），没拆的写进 `movable_rough` 并注明原因。

### T1 实测

T1 带运动重新生成一次：683 秒、$3.49。之后的修复轮修掉暗色背景下地形发灰的问题，重新打包，再做一轮审查和修改：4 次调用、$0.60；评估通过（`js_errors` 0、可部署）；审查第一次 1 个 error，修改后仍剩 1 个，另有 5 个 warning（上一轮是 2 个 error，修改后剩 8 个）。数字来自 [motion_t1.json](media/site/motion_t1.json)。

每行一节，p = 0.1 / 0.4 / 0.7 / 0.95：

![T1 模型运动截图表](media/site/motion_t1.jpg)

模型：ZTZ-99A、ZTL-11、Changhe Z-10，作者 42manako，CC BY 4.0，已减面压缩。

图里 ZTL-11 沿路径开过来，轮子转动，车后扬尘；Z-10 飞过城市，旋翼是一个半透明旋转圆盘；99A 跟着路径移动和转向。

### T1 录屏

用当前代码（`feat/site-motion` 7a35dd1）从同一份 plan、theme、节代码和模型重新打包，再用 `app.site.record` 录屏：15 秒、1920×1080、30 fps，共 450 帧；墙钟 777 秒，每帧 1.73 秒（SwiftShader 软件渲染）；MP4 20.0 MB（CRF 18）；页面错误 0。

每隔 64 帧（约 2.1 秒）取一帧：

![T1 录屏 8 帧](media/site/t1_motion_frames.jpg)

模型：ZTZ-99A、ZTL-11、Changhe Z-10，作者 42manako，CC BY 4.0，已减面压缩。

6 秒片段（第 6–12 秒，ZTL-11 行驶、Z-10 飞行、三者对比，CRF 23，4.4 MB）：[t1_motion_6s.mp4](media/site/t1_motion_6s.mp4)

看到的：ZTL-11 开过来时 8 个轮子在转，车后有扬尘；Z-10 的旋翼是圆盘，在暗背景上偏亮、偏不透明；对比节里两辆车一起开，Z-10 在后上方飞；各节的部件卡片都在画面上。99A 的炮塔没有转：它的炮塔、炮管在 `movable_rough` 里，`aim` 什么都不做，整车一起转向。天空大体是暗色，但 99A 部件节和 ZTL-11 节的地平线发灰蓝，Z-10 节的城市背景偏暖红，各节之间不完全一致。

### 限制

- T1 三个模型里只有 ZTL-11 的轮子拆成功了。99A 的炮塔、炮管和 Z-10 的旋翼按规则拆出来以后，看图发现不对，都被手工否掉了：Sketchfab 模型的网格是按材质切的，用包围盒选三角形会把车体或机身一起切下来一块。所以 Z-10 的旋翼是替代的圆盘（`rotorDisc`），99A 的炮塔和炮管不能单独转动，整车一起动。
- 履带不会滚动。
- 要做真正的关节运动（炮塔转、炮管俯仰、旋翼和履带转），需要部件本来就分开或者带骨骼的模型。

## 设计、sub-agent 和统一检查

代码在 `server/app/site/design.py`、`workers.py`、`review.py`。

- **设计约定** `theme.json`：`palette`（bg、ink、dim、accent、accent2）、`font`、`type`（rem）、`moods`（每个 mood 的 light、env、fog、ground、sky）、`mood_default`、`post`（bloom、dof、grain、vignette）、`layout`（文案栏在 left / right / center）、`hotspot_style`、`notes`。plan 先于 design 运行，所以 plan 起 mood 名，design 给每个名字补上参数。mood 和后期参数的格式以运行时 `kit.js` 为准（集成步骤统一了两边的格式，写进接口约定，见 [SITE_CONTRACT §6.1](SITE_CONTRACT.md#61-mood-和-post-的格式集成时统一以运行时-kitjs-为准)）。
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

实测：一个 2D canvas 演示页录 6 秒用了 65 秒，约每帧 0.36 秒，所以 30 秒至少 3 分钟；three.js 网站在 SwiftShader 下更慢：T1（三个模型）录 15 秒（450 帧，1920×1080、30 fps）用了 716 秒，约每帧 1.6 秒，MP4 16.6 MB。6 秒片段：[t1_record_6s.mp4](media/site/t1_record_6s.mp4)。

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

数据在 [docs/media/site/acceptance.json](media/site/acceptance.json)。三个用例 2026-12-04 并行跑完一次；看图后修了运行时、评估和减面，再用当前代码（`57b7db8`）重新打包、重新评估三个 dist，不重新调用 Bedrock。所以用时和成本是第一次运行的，dist、三角形、draw call 和评估是重新打包后的。

| | T1 showcase | T2 story | T3 brand |
|---|---|---|---|
| 标题 | 钢铁三层：中国陆军新一代主战装备 | 光合作用：叶片里的太阳能工厂 | 焙光 · 咖啡烘焙工作室 |
| 节数 | 6 | 6 | 5 |
| 「自动」选到的预置 | `dark-showroom` 暗场展厅 | `minimal-editorial` 极简杂志 | `night-neon` 夜景霓虹 |
| 检索 | 26.8 秒 / $0.12 | 14.4 秒 / $0.09 | 20.6 秒 / $0.11 |
| 规划 | 73.4 秒 / $0.31 | 28.4 秒 / $0.10 | 26.8 秒 / $0.08 |
| 模型导入与优化 | 95.4 秒 / $0.25 | 不用模型 | 不用模型 |
| 样张与设计约定 | 304.3 秒 / $0.91 | 226.6 秒 / $0.73 | 209.0 秒 / $0.69 |
| 并行写节 | 240.2 秒 / $2.11（5 组） | 227.2 秒 / $2.38（3 组） | 210.6 秒 / $1.72（2 组） |
| 统一检查 | 238.6 秒 / $0.96 | 41.8 秒 / $0.07 | 277.1 秒 / $1.18 |
| 评估 | 37.9 秒 | 35.7 秒 | 33.2 秒 |
| 录屏 | 566.7 秒（15 秒视频） | 未选 | 未选 |
| 总用时（不含录屏） | 1022 秒 | 599 秒 | 773 秒 |
| Bedrock 成本（按用量计量） | $4.65，36 次调用 | $3.37，20 次 | $3.78，24 次 |
| 退回标题节的节 | 无 | 无 | 无 |
| 统一检查 error 前 → 后 | 3 → 2（4 个 warn） | 0 → 0（2 个 warn） | 3 → 1（6 个 warn） |
| 评估必须项 | 7/7 通过 | 7/7 通过 | 7/7 通过 |
| 评估建议项 | 5 通过，`vision_hotspot_copy` 未开启 | 3 通过，`camera_clip`、`hotspots_shown` 不适用，`vision_hotspot_copy` 未开启 | 同 T2 |
| dist / 首屏 | 10.5 MB（43 个文件）/ 9.6 MB | 2.9 MB（40）/ 2.0 MB | 2.9 MB（39）/ 2.0 MB |
| 每帧最多三角形 | 384,918（compare@0.15） | 173,038（outro@0.15） | 66,204（roast@0.5） |
| 最多 draw call（场景 pass 含阴影 / 含后期整帧） | 156 / 170 | 16 / 16 | 13 / 27 |
| 标注 | 18 个都在画面内、不压文案；11 个计划标注都在各自时刻显示 | 17 个都在画面内、不压文案 | 9 个都在画面内、不压文案 |
| 许可证页 | 有，3 个模型都允许部署 | 有，没有外部模型 | 有，没有外部模型 |

第一次运行时统一检查剩下的 error：T1 是 ztl-11 中段镜头过近、车尾被右边缘裁掉，以及 compare 节每帧 572,835 三角形超出 40 万预算（减面修复后重新打包是 384,918）；T3 是 origin 末帧热点卡片被右边缘裁切（重新打包后评估的 `hotspots` 按截图实测 9 个标注都在画面内）。

T1 各节 p=0.5：

![T1 各节 p=0.5 总览](media/site/acc_t1.jpg)

模型：ZTZ-99A、ZTL-11、Changhe Z-10，作者 42manako，CC BY 4.0，已减面压缩。

T2 各节 p=0.5：

![T2 各节 p=0.5 总览](media/site/acc_t2.jpg)

T3 各节 p=0.5：

![T3 各节 p=0.5 总览](media/site/acc_t3.jpg)

T1 录屏：15 秒、1920×1080、30 fps，450 帧，录制 716 秒，MP4 16.6 MB（留在作业目录，不提交）。仓库里是 6 秒片段 [t1_record_6s.mp4](media/site/t1_record_6s.mp4) 和抽帧图：

![T1 录屏抽帧](media/site/t1_record_frames.jpg)

#### 看图后修掉的问题

| 问题 | 修复 | 提交 |
|---|---|---|
| kit 粒子的 `drift` 写成一个数时得到 NaN 位置，three.js 控制台报错（T3 第一次评估 `js_errors` 不通过） | `drift` 可以是数；sub-agent 能看到控制台错误 | `48decd6` |
| 程序化地形和地面共面，块状闪烁 | 地形下沉并加 polygonOffset | `48decd6` |
| T1 对比节每帧约 57 万三角形，超出 40 万预算（第一次评估 `triangles` 不通过） | 配角恢复 3 万面预算；超预算的节不接受 submit；减面在 UV 接缝停住时（ZTL-11 只能到 9.4 万）按图元分配预算、保留接缝，必要时用 meshopt Permissive | `48decd6`、`65c148e`、`fcbcd8b`、`1abe16e`、`0a288fb` |
| 光滑无限地面把主光、轮廓光反射成一大团，bloom 后压住文案 | 地面粗糙度至少 0.55、金属度最多 0.3 | `9315994` |
| 标注压住文案栏或出画 | 统一检查把标注投影检查作为 error 交回作者；plan 提示词说明文案栏占屏幕一侧；运行时把标注卡片限制在文案栏外；评估用截图里实测的标注和文案栏矩形 | `65c148e`、`a84148a`、`a00fa51`、`48863a6` |
| 计划里的标注有的节没有显示 | 运行时在每个计划标注的时刻自己显示它；评估加 `hotspots_shown` | `e4bb38d` |
| 标题单字成行、字号太小、文案背板太硬、标注卡片太淡 | 平衡标题换行（`fitHeadings`）、字号下限、文案栏柔和渐变背板、标注卡片实底 + 模糊 | `a84148a`、`ec09a69` |

重新打包后的评估：T1 第一次 `triangles` 不通过、`hotspots` 建议项不通过，中间一次只剩 `hotspots`，现在全部通过；T3 第一次 `js_errors` 不通过，现在全部通过；T2 一直通过，现在 `hotspots` 也有了实测结果。T1 资产 web.glb 合计从 227,926 降到 163,238 三角形。

修复前后（T1 parts-99a p=0.3 和 ztl-11 p=0.6，修复后显示计划标注「复合防护」，标注卡片是实底）：

![T1 修复前后](media/site/before_after_t1.jpg)

模型：ZTZ-99A、ZTL-11、Changhe Z-10，作者 42manako，CC BY 4.0，已减面压缩。

## 各部分的实测

各部分开发时的单独实测（不是端到端验收）：

| 部分 | 做了什么 | 用时 | Bedrock |
|---|---|---|---|
| 规划 | showcase：两个模型、6 节，2 次检索 + 规划 + 1 次修复（第一稿 1 个问题：结尾正文有个没出处的数字），最终校验无问题 | 109 秒 | $0.42 |
| 规划 | story：「光合作用」、无模型、6 节，第一次就没有问题，12 条事实 | 45 秒 | $0.19 |
| 设计 + sub-agent | story 3 节，「自动」选到 `minimal-editorial`；样张 1 轮（0 error、4 warning），一个 sub-agent 写 2 节（5 轮、7 次工具调用，两节都通过）；每帧 3.6k / 15.4k 三角形、13 draw call | 5 分 22 秒 | $1.49 |
| 运行时 | 4 节演示站（标题兜底节、自定义模型节、纯程序化节、自动取景节），10 张截图，无错误 | 22.6 秒 | — |

设计实测里视觉检查的 warning 是对的：标注卡片带了底色（主题要求无底色）、粒子飘过参数表、一个六边形贴近右边缘；结尾节的树没有接地阴影，看起来有点悬空。

## 已知限制

- 单页、4–10 节、纯静态，没有后端交互。
- 这台机器没有 GPU：截图和录屏都是 SwiftShader 软件渲染，着色器编译后截图约 1–1.4 秒一张；录屏约每帧 1.6 秒（T1 15 秒录了 716 秒）；在用户的浏览器里是硬件 WebGL，性能数字以评估里的三角形和 draw call 为准。
- 运行时预加载全部模型，首屏大小 ≈ 所有模型之和，模型多时受 15 MB 首屏预算限制。
- 贴图只用 WebP（没有 KTX2 编码器）。
- 部件名来自节点名时没有意义（Sketchfab 常见），标注依赖视觉标注部件；校验器查不出标注挂错部件，靠 sub-agent 自查和统一检查。
- 景深（BokehPass）要多渲染一遍场景，默认关。
- 部署只写了代码和 mock 测试，验收没有创建任何真实 AWS 资源；删除网站不删 S3 上的文件；地址要带 `index.html`。
- `build_page` 用硬链接把模型放进 `dist/`；重建 `web.glb` 时要写新文件再改名，不能原地改写，否则已有的 `dist/` 跟着变。
- 统一检查还不会把评估的 `hotspots_shown` 缺失交回写节的作者改；现在运行时自己在计划时刻显示每个标注，所以 T1 通过。
- 有的节自己画的卡片会压住 3D 物体（T2）。
- 标题会在词中间断行（T3「焙光，自 / 家烘焙咖啡」）：`fitHeadings` 只处理单字成行。
- 物体会被画面右边缘切掉（T3 roast）。
- 深色直升机在深色天空上对比度低（T1）；对比节里的模型在画面里偏小（T1）。
- 参数表逐行出现，所以 p=0.5 的静帧里可能有淡出或空着的行。这是设计如此，不是错误。
- 整个标注淡入的过程中，标注卡片看起来很淡。
- ZTL-11 减到 3 万面时 UV 块很碎，近看仍有部分贴图拉伸。
- 「自动」预置按 plan 和关键词选。
