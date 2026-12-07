# explainer_video_platform

用一句话做出讲解视频、图像、音乐和数字人口播，或者用一张工作流图把它们串起来。讲解视频是原理讲解、幻灯片式讲解，不做 AI 短剧。

## 平台能力

| 能力 | 怎么做 | 入口 |
|---|---|---|
| 讲解视频 | 联网检索事实 → Opus 5.5 写旁白和分镜 → 按配音的词级时间让画面卡点 → 写绘制代码 → 统一检查、渲染、自动评估；Polly 旁白、逐字字幕、背景音乐和音效，FFmpeg 合成 MP4。Canvas 有快速（约 2 分钟、$1）和精细（样张 + 并行 sub-agent，约 11 分钟、$3.6）两种模式，12 个画风可选。三种渲染方式：Canvas、Remotion 动效卡、3D 白模预演 | [工作台](#讲解视频工作台)、[两种模式](docs/CANVAS_AGENTS.md#两种模式)、[画风预置](docs/CANVAS_PRESETS.md) |
| 动效编辑 | Remotion 作品可以在剪映式编辑器里改文案、镜头和配音，Opus 助手按一句话改参数或重写一段画面 | [动效编辑器](#动效编辑器) |
| 单独生成 | 图像（Qwen-Image 2.1）、视频（MiniMax H3）、音乐（YuE2-3B；Suno v6 可选）、数字人（InfiniteTalk / LongCat）、图生 3D（Hunyuan3D-2mini） | [单独生成](#单独生成) |
| 3D 网站 | 一个主题 + 可选的 3D 模型（Sketchfab CC 模型、素材库或上传的 GLB，也可以不用模型）→ 滚动叙事的电影感静态网站：Opus 规划每节的镜头和文案，sub-agent 并行写各节、截图自查，统一检查、评估、许可证页；可选录屏 MP4 和一键部署到 S3 + CloudFront。6 个风格预置 | [3D 网站](#3d-网站)、[docs/SITE.md](docs/SITE.md) |
| 编排 | 节点图工作流：缓存、人工审核、候选数、拖拽编辑器，一句话让 Agent 生成或修改工作流 | [工作流](#工作流) |
| 对话创作 | 说一句话出图、出 MV，再说「改成夜景」只重跑需要的节点；引导创作是同一个 Agent 的表单模式 | [对话与引导创作](#对话与引导创作) |
| 资产与管理 | 素材库（图片、音视频、3D 模型）、项目、任务中心（审核收件箱）、完成通知 | [素材库与项目](#素材库与项目)、[任务中心](#任务中心与通知) |
| 自我改进 | 「不满意」反馈 → Opus 分析 → 聚类 → 起草 skill 修改并做改前改后对比 → 开 PR，人工合并才生效 | [反馈与改进](#反馈与改进) |
| 云上 GPU | 平台自己启停 EC2 GPU，按需 / Spot、换可用区重试，闲置 15 分钟自动终止 | [云上 GPU](#云上-gpu) |

平台分两层：
- **基础版**：一个 agent skill（[skills/explainer-video-pipeline/](skills/explainer-video-pipeline/)）加一个本地网页工作室，只用 CPU 和 Bedrock / Polly，就能出讲解视频。
- **生成模块**：五个自部署的开源模型，跑在平台自己启停的 EC2 GPU 上。可以单独用，也可以给讲解视频配插图、实拍镜头和背景音乐，或在工作流里串起来。

## 界面一览

![工作室界面演示](docs/media/demo.gif)

约 70 秒的界面浏览，用的是以前真实跑出来的结果：工作台和成片、对话创作、工作流和编辑器、任务中心、素材库、图像 / 视频 / 音乐、数字人、反馈与改进、设置。

| | |
|---|---|
| ![工作台](docs/media/screens/workbench.png)<br>工作台：一句话主题，选时长、画幅、音乐和 AI 素材 | ![成片](docs/media/screens/job.png)<br>成片页：视频、制作步骤和每段分镜 |
| ![对话创作](docs/media/screens/chat.png)<br>对话创作：说一句话生成插画，再说「改成夜景」只重跑需要的节点 | ![工作流](docs/media/screens/workflow_candidates.png)<br>工作流运行：节点状态、缓存命中和图像候选 |
| ![编辑器](docs/media/screens/editor.png)<br>拖拽编辑器：节点库、连线和参数面板 | ![数字人](docs/media/screens/avatar.png)<br>数字人：场景预设、模型选择和生成记录 |
| ![反馈与改进](docs/media/screens/feedback_proposal.png)<br>改进提案：diff、改前改后 QC 对比和 PR 链接 | ![设置](docs/media/screens/settings.png)<br>设置：各 GPU 模块的实例状态和自动关机 |
| ![Canvas 快速模式和画风](docs/media/canvas-agents/workbench-modes-fast.jpg)<br>Canvas 快速 / 精细切换和画风卡片（[两种模式](docs/CANVAS_AGENTS.md#两种模式)、[画风预置](docs/CANVAS_PRESETS.md)） | ![Canvas 精细模式](docs/media/canvas-agents/workbench-modes-fine.jpg)<br>精细模式多一个「样张需人工确认」 |

## 快速开始

```bash
scripts/studio.sh start    # 打开 http://127.0.0.1:8765
scripts/studio.sh status   # 查看是否在运行
scripts/studio.sh stop
```

- 工作室只监听 `127.0.0.1`。从另一台电脑访问时，用 SSM 端口转发或 `ssh -L` 把 8765 端口转到本地。
- 依赖（Python venv、Playwright Chromium、带 libass 的 FFmpeg、Node）和每个页面的用法见 [docs/STUDIO.md](docs/STUDIO.md)。
- 只用基础版、不开工作室：按 [skills/explainer-video-pipeline/SKILL.md](skills/explainer-video-pipeline/SKILL.md) 的步骤，在 agent 里一句话出片。
- 生成模块要先在 AWS 账户里准备 GPU 后端，见 [infra/gpu_ec2/](infra/gpu_ec2/) 和 [docs/DESIGN.md](docs/DESIGN.md) 第 4 节。

## 平台架构

```mermaid
flowchart LR
  U[浏览器<br/>工作台 / 对话 / 工作流 / 编辑器 / 设置] -->|127.0.0.1:8765| API

  subgraph Studio[工作室（一台 CPU 机器）]
    API[FastAPI + React 前端]
    API --> P[讲解视频流水线<br/>pipeline.py]
    API --> WF[工作流引擎<br/>缓存 / 审核 / 候选]
    API --> CH[对话 Agent]
    API --> ME[动效编辑器 + Opus 助手]
    API --> FB[反馈与改进]
    API --> MG[素材库 / 项目 / 任务中心 / 设置]
    API --> SG[3D 网站生成<br/>规划 → 并行写节 → 检查 → 评估]
    SG --> R
    CH --> WF
    WF --> P
    P --> R[渲染：Playwright Canvas /<br/>Remotion / three.js 预演]
    P --> AV[Whisper 字幕 · 混音 · FFmpeg]
    P --> CA[Canvas sub-agents<br/>样张 + kit → 并行分镜 → 统一检查 → 评估]
    CA --> R
    P --> G[GPU 客户端 gpu_ec2]
    WF --> G
    D[(data/：作品、工作流缓存、<br/>素材、对话、通知、3D 网站)]
  end

  P --> WS[AgentCore Gateway<br/>Web Search]
  P & WF & CH & ME & FB & CA & SG --> B[Bedrock<br/>Claude Opus 5.5]
  SG --> WS
  SG -->|导入 CC 模型| SF[Sketchfab<br/>Download API]
  SG -->|人工点部署| CF[S3 + CloudFront<br/>静态网站]
  P & WF --> PO[Amazon Polly]
  G -->|任务 JSON + 结果| S3[(S3 任务队列<br/>和模型权重缓存)]
  S3 --- E1[EC2 GPU worker<br/>图像 · 音乐 · 数字人 · 图生 3D<br/>us-east-1]
  S3 --- E2[EC2 GPU worker<br/>视频 MiniMax H3<br/>ap-south-1]
  FB -->|起草修改| GH[GitHub PR<br/>人工合并]
```

- **GPU 只跑生成模型。** 编排、Agent、代码绘制、配音、字幕、渲染都在工作室这台 CPU 机器上。
- **GPU 按任务开机。** 客户端把任务写进 S3，没有实例时启动一台；worker 处理完任务，闲置 15 分钟后自己终止，开机满 4 小时强制终止。每个模块最多一台。
- **所有生成都是异步任务。** 前端提交后轮询进度，GPU 冷启动几分钟也不会让请求超时。
- 设计取舍（为什么用 EC2 而不是 SageMaker、各模块的区域和机型）见 [docs/DESIGN.md](docs/DESIGN.md)。

## 功能模块

### 讲解视频（工作台）

1. 写一句主题，选时长（30–120 秒）、横屏或竖屏。
2. 理解需求并联网检索（Amazon Bedrock AgentCore Web Search）：Opus 写检索词，只保留有出处的事实，作品页列出资料来源。
3. Opus 5.5 写旁白和分镜，每段标出关键词（beat）和这时画面上要出现什么。
4. Polly 合成旁白：多音字按拼音读（如调优），英文词按英语读，缩写逐个字母读。每段时长由真实语音长度决定；Polly 的词级时间把每个关键词换算成帧，画面在说到这个词时变化。
5. Canvas 渲染时选模式和画风（[docs/CANVAS_AGENTS.md](docs/CANVAS_AGENTS.md#两种模式)）：
   - **画风**：12 个预置（暗场发布会、宣纸白描、黑板粉笔、白板马克笔、工程蓝图、3B1B 式数学……）或「自动」按主题挑，工作台里是带预览图的卡片（[docs/CANVAS_PRESETS.md](docs/CANVAS_PRESETS.md)）。每个预置的设计约定和画法库预先生成好，配色和字号固定。
   - **快速**（默认）：每段一次 Opus 调用，全部段落同时写，一次统一检查自动修 error，4 路并行渲染。实测 60 秒横屏 129–147 秒、Bedrock $0.88–1.20；45 秒竖屏 128 秒、$1.02。
   - **精细**：画面由多个 sub-agent 并行完成，实测 60 秒横屏 646 秒（约 11 分钟）、$3.64：
   - **样张**：Opus 挑信息最密的一段，在画风的 `style.json` 和共用画法库 `kit.js` 上写样张，自己截图检查，第一轮没问题就不跑第二轮；分镜写好就开始，和配音并行。勾选「样张需人工确认」时，任务停下等你通过或带意见重做。
   - **并行分镜**：每个 sub-agent 负责相邻 2–3 段，循环执行写代码 → 静态检查 → 渲染截图 → 自己看 → 改，满意了再提交。
   - **统一检查**：全片总览图 + 组与组交界的帧，一次视觉调用找风格不一致、重叠、出界、压字幕，问题交回原来的 sub-agent 改。
   - **评估**（两种模式都跑）：音画时长、帧数、标题卡兜底、旁白和音乐电平、长时间静止、关键词时刻画面是否变化、字幕覆盖率，写成评估报告。
   - 5 个题目的盲评里，人的打分新旧流程持平（2:2:1），新流程贵 5 倍、慢 3 倍，所以两种都留。设 `EVP_FAST_EXTRAS=0` 回到最早的单次调用流程（不检索、不用画风、不检查）。
6. Whisper 生成逐字高亮字幕。音效按帧放置，背景音乐在人声出现时自动压低。
7. 可选背景：例如北宋地图，地点按经纬度标在正确位置（见 [苏轼示例](examples/sushi-8-places/)）。
8. 可选 AI 素材，和配音同时生成：
   - **AI 插图**（最多 4 张）：分镜挑出适合配图的段落，作为整幅背景或左右半幅。
   - **AI 视频镜头**（最多 2 段）：5 秒实拍感镜头，循环到整段长度，作为背景，上面叠文字和图表。
   - **AI 背景音乐**：按主题写英文风格词生成纯音乐，风格词带按画面节奏选的速度（BPM）、非鼓的稳定律动和完整收尾。生成后用 Whisper 检查，有人声就重试，再不行退回古琴或合成垫乐。混音时音乐开头配开头、原曲结尾配最后几段，接缝放在换镜头处并对齐节拍（[卡点配乐](docs/MUSIC.md#11-配乐卡点2026-12-07)）。Suno 的 API key 可在设置页配置，暂不使用（[Suno](docs/MUSIC.md#10-suno备选未接入)）。
9. 音乐也可以选合成垫乐、公有领域古琴录音（《秋风词》）或不要音乐。

三种渲染方式：

| 渲染方式 | 画面 | 检查 | 说明 |
|---|---|---|---|
| Canvas（默认） | 每段一个 Canvas 2D `draw()` 函数，共用画风预置的设计约定和 `kit.js`；快速模式每段一次 Opus 调用，精细模式由并行的 sub-agent 写成；Playwright 4 路并行逐帧截图 | 全片统一检查（精细模式另有样张和 sub-agent 自查）；评估报告。写坏的段落换成标题卡 | [docs/CANVAS_AGENTS.md](docs/CANVAS_AGENTS.md)、[docs/CANVAS_PRESETS.md](docs/CANVAS_PRESETS.md) |
| Remotion 动效卡 | Opus 从 [video-shotcraft](https://github.com/Vincentwei1021/video-shotcraft) 的 122 张镜头配方卡里给每段挑一张，写成 React 组件 | 版面检查：每段 5 张截图，一次视觉调用找出裁切、重叠、侵入字幕区等问题，有明显问题就带着清单重写一次（`EVP_LAYOUT_CHECK=0` 关闭） | [docs/REMOTION_CONTRACT.md](docs/REMOTION_CONTRACT.md) |
| 3D 白模预演 | Opus 规划带真实尺寸（米）的 3D 资产、布景和每段的镜头，时间点写成旁白里的字（例如「点火」）；Remotion + three.js 在 CPU 上渲染 | 镜头编译器把字换算成帧，逐帧检查相机穿模、目标出画、跳变；有 error 的镜头让 Opus 重写，最多 2 轮，还不行换成自动环绕镜头 | [docs/PREVIS_CONTRACT.md](docs/PREVIS_CONTRACT.md) |

3D 预演在 1080p 带阴影时每秒约渲染 5–6 帧；作品页多一个「镜头」标签：静帧、俯视路径图、检查报告、独立片段，可以单独重渲一个镜头。

### 动效编辑器

Remotion 和 3D 预演的作品都留下一个完整的 Remotion 工程。作品页点「在动效编辑器中打开」，进入 shotcraft 的剪映式编辑器（多轨时间线、属性面板、实时预览）。

- 改字幕和每段的文案、颜色、字号，挪动、裁剪、变速镜头，换成别的动效卡。「保存为新版本」渲染出 v2、v3……，原片保留。
- **Opus 助手**（[docs/MOTION_ASSIST_CONTRACT.md](docs/MOTION_ASSIST_CONTRACT.md)）：一句话改标题、颜色、字幕、镜头时长和速度，2–3 秒出结果，可撤销；要改画面结构（如「柱状图换成折线图」）时 Opus 重写这一段代码，经类型检查、静帧和版式检查后给出新静帧，约 80 秒，确认后才替换。
- **配音面板**（[docs/REVOICE_CONTRACT.md](docs/REVOICE_CONTRACT.md)）：「检查一致性」让 Opus 通读旁白、字幕和画面参数，找出对不上的地方并起草修改；「重新配音改动的段落」只重配改过的段落，用 Whisper 重新对齐字幕，约 15–50 秒。每个版本保存自己的配音。
- 编辑器经工作室的 `/motion/` 路径访问，同一条端口转发即可。每台机器先运行一次 `infra/motion/setup.sh`。

### 3D 网站

`/site`，设计、步骤和实测见 [docs/SITE.md](docs/SITE.md)，接口约定见 [docs/SITE_CONTRACT.md](docs/SITE_CONTRACT.md)。

1. 写一个主题（任意题目），选网站类型（showcase 展示、story 叙事、place 漫游、brand 品牌，或「自动」）、节数（4–10）和风格预置（6 个：暗场展厅、白色影棚、户外黄昏、工程蓝图、夜景霓虹、极简杂志，或「自动」）。
2. 选模型，也可以不选：Sketchfab 链接（导入前显示许可证；CC BY / CC0 / CC BY-SA 可以部署，Standard 只能本地预览，NC / ND 拒绝）、素材库或上传的 GLB。模型按真实尺寸缩放，减面到主角 15 万 / 配角 3 万三角形，meshopt 压缩，贴图转 WebP。
3. 联网检索事实，Opus 规划每一节的镜头关键帧、文案、部件标注和参数（数字带出处），程序校验相机不穿模、标注的部件存在。
4. 样张与设计约定（可人工确认）→ 多个 sub-agent 并行写各节（写 → 检查 → 截图 → 自查 → 改）→ 统一检查 → 打包 → 评估（JS 错误、空白画面、大小、三角形和 draw call 预算、许可证）。
5. 模型自己也会动：车辆沿路径开、直升机飞，能拆出可动部件时轮子、旋翼和炮塔也会转，见 [模型运动](docs/SITE.md#模型运动)。
6. 网站是纯静态的 `dist/`（three 0.178.0 vendored，不依赖 CDN），工作室里 `/sites/<id>/` 预览；附许可证与署名页。可选滚动录屏 MP4（可导入素材库），部署要人工点按钮，有许可证限制的模型会拦住部署。

验收实测（三个用例并行，「自动」预置，不部署）：T1 showcase（三个 CC BY 模型）17 分钟、$4.65，dist 10.5 MB；T2 story（无模型）10 分钟、$3.37，2.9 MB；T3 brand（无模型）13 分钟、$3.78，2.9 MB。三个都通过评估的必须项，建议项没有失败。详见 [docs/SITE.md](docs/SITE.md#结果)。

![T1 各节 p=0.5 总览](docs/media/site/acc_t1.jpg)

模型：ZTZ-99A、ZTL-11、Changhe Z-10，作者 42manako，CC BY 4.0，已减面压缩。

**参考案例**

- **[VibeFather](https://vibefather.ai/)**：用 AI 编程工具做网站的模板库，有一千多个在线演示站（落地页、作品集、电商、3D / WebGL、浏览器小游戏等）。每个案例都标出生成它的模型和工具（Opus 5.5、GPT-6.1、Gemini 4、GLM-5.4、Kimi K3.1、MiniMax M4、DeepSeek V4.1 等），并附上生成它的完整提示词和一份 `DESIGN.md` 设计规范（颜色、字体、间距、组件、动效）。同一提示词还有不同模型的对比页。可以用来参考风格预置、提示词写法和各模型做网站的效果。演示、`DESIGN.md` 和大部分提示词按 CC BY-NC 4.0 免费用于个人非商用；商用和 Pro 提示词、演示源码需要付费。
- **[桜幻想 Sakura Fantasy](https://sakura.billpwchan.art/)**（[源码](https://github.com/billpwchan/sakura-fantasy)）：在浏览器里实时渲染的日本河谷乘船之旅，three.js 加约 1 万行原生 JavaScript，不用引擎和框架。七个场景（晨雾浅滩、樱花道、朱红太鼓桥、五重塔村、竹林峡、千本鸟居、湖中鸟居），四季、任意时刻、五种天气；植物来自日本真实植物的 CC0 扫描，船夫用双骨骼 IK 摇橹，水面有拉伸碎裂的倒影和船尾波；配乐按地点、季节和时刻实时作曲（筝、尺八、笙，加京都等地的寺院和庭园录音）。作者说明全部代码、着色器、Blender 资产脚本和音频构建由 Claude Code 编写，自己负责方向和按截图、真机帧时间审阅。可参考镜头叙事、光照天气、水面、实时配乐和性能分级加载的做法。代码 MIT，资产各自许可（CC0、公有领域和少量 CC BY）。
- **[awesome-design-md](https://github.com/VoltAgent/awesome-design-md)**：VoltAgent 整理的 `DESIGN.md` 合集，134 份，从知名网站（Anthropic、OpenAI、Runway、Cursor、GitHub、Svelte 等）分析出来的设计系统，按 AI 平台、开发工具等分类。`DESIGN.md` 是给 AI 读的纯 Markdown 设计规范：配色、字体、间距、组件和规则写在一个文件里，放进项目根目录，让编程 agent 按它生成风格一致的界面（`AGENTS.md` 管怎么构建，`DESIGN.md` 管长什么样）。可以参考它的结构来写我们风格预置的设计约定。仓库 MIT 许可；文件描述的是各品牌的视觉风格，生成网站时借鉴写法，不照搬品牌标识。

### 单独生成

| 页面 | 模型 | 能做什么 |
|---|---|---|
| 图像 | Qwen-Image 2.1 | 1080p 图片，16:9 / 9:16 / 1:1，可选透明背景 PNG。[docs/IMAGE.md](docs/IMAGE.md) |
| AI 视频 | MiniMax H3 | 768p、5 秒、带声音的片子，16:9 或 9:16。[docs/VIDEO.md](docs/VIDEO.md) |
| 音乐 | YuE2-3B | 歌曲或纯音乐，48 kHz 立体声 FLAC，附乐谱。可写「编排说明」控制乐器和段落，不会被唱出来。[docs/MUSIC.md](docs/MUSIC.md) |
| 音乐（可选） | Suno v6（闭源 SaaS） | 可选，目前只在设置页配置 API key 和服务地址，还不用来生成，背景音乐仍用 YuE2。Suno 没有公开的自助 API，key 来自合作伙伴计划或第三方网关。[docs/MUSIC.md §10](docs/MUSIC.md#10-suno备选未接入) |
| 数字人 | InfiniteTalk（默认）、LongCat-Video-Avatar 1.5 | 一张人像（或参考视频）加口播稿（Polly 合成）或音频，生成口型同步、带头部和上半身动作的口播视频，480p / 720p，横屏或竖屏。超过 55 秒自动按句子分段再拼接。用于电商、商超口播和直播间预录片段，离线生成，不是实时直播。只用有权使用的人像。[docs/AVATAR.md](docs/AVATAR.md) |
| 3D 模型（素材库） | Opus 参数化规格；Qwen-Image 概念图 + Hunyuan3D-2mini | 一句话写参数化规格（机械、建筑、示意结构），或图生 3D，或上传 GLB 后按目标尺寸缩放；都存成带真实尺寸的 GLB，生成 4 秒转台视频，查看器里可以拖动自由度滑块看联动。[docs/MESH.md](docs/MESH.md) |

每个生成页顶部显示 GPU 状态：已就绪、启动中，或已缩到 0（提交后自动启动）。

### 工作流

`/workflow` 用节点图把生成步骤串起来，设计和实测见 [docs/WORKFLOW.md](docs/WORKFLOW.md)。

- **节点库**：文本输入、素材输入；Agent 写作、写词、写图像/视频提示词、写音乐风格；生图、生视频（可用首帧图）、生成音乐；Polly 语音合成、数字人口播；讲解视频（整条基础版流水线作为一个节点）；配乐合成；人工审核；自动质检（时长、分辨率、响度、纯音乐里有没有人声）；保存作品。
- **快捷开始**：一句话做 MV、科普讲解视频（AI 插图 + AI 背景音乐）、封面图、商品口播（数字人）。
- **一句话生成工作流**：Agent 读节点声明写出工作流，校验不通过就带着错误重写，最多 3 轮。实测 5 个不同的句子都是第 1 轮通过。右侧「AI 助手」按一句话改图，页面显示改了什么。
- **拖拽编辑器**（`/workflow/edit/:id`）：节点库、按端口类型连线、参数面板、自动布局、校验、保存、运行，节点位置随工作流保存。
- **缓存**：每个节点的结果按「类型 + 参数 + 输入」缓存。实测把 MV 的视频 seed 改掉重跑，上游 5 个节点全部命中缓存，2 分钟就能审核（第一次 14 分钟）。
- **候选数**：GPU 生成节点可以设 2–4 个候选（seed、seed+1…），审核时选一个往下走；候选全部来自缓存时沿用上次的选择。
- **人工审核和重跑**：审核节点暂停等批准或打回；失败的节点可以单独重跑，上游不动。

### 对话与引导创作

`/chat` 和 `/guide`，设计见 [docs/DESIGN.md](docs/DESIGN.md) 第 7 节。

- Agent 判断要图像、视频、音乐还是组合，信息不够时最多追问 3 次，然后生成工作流、校验并运行。进度、中间结果和审核都在对话里显示。
- 说「改成夜景」时 Agent 只改需要改的节点，其余节点命中缓存。实测改图只重跑 2 个节点，89 秒出图。
- 「引导创作」是同一个 Agent 的 3 步表单，适合不熟悉提示词的用户。

### 素材库与项目

`/library` 和 `/projects`：上传图片、音频、视频和 GLB（按文件头校验格式，上限 200 MB，自动生成缩略图和元数据），导入已生成的作品，在工作流里用「素材输入」节点引用；作品和素材可以按项目分组。

### 任务中心与通知

`/tasks` 把讲解视频、单页生成和工作流运行放在一个列表里，带审核收件箱（预览、候选选择）。完成、失败、等待审核时发通知：页面内的铃铛，设置里打开后也弹浏览器通知；服务重启后不重复通知。

### 设置

`/settings`：每个 GPU 模块一张卡片（状态、实例、价格、容量尝试顺序、worker 日志、带确认的开关机）、本月成本和预算、S3 模型缓存、通知和外观设置。

### 反馈与改进

`/feedback`，设计见 [docs/DESIGN.md](docs/DESIGN.md) 第 8 节。

- 作品页、工作流、图像、视频、音乐、数字人页都有「不满意」按钮：选原因（画面、声音、字幕、内容、节奏、其他）并写一句话。系统保存当时的运行记录、质检指标和 skill 版本。
- Opus 分析问题出在哪一层：偶然失败就用新 seed 或新提示词重跑那一步；规则问题归进聚类（例如 `storyboard:overrun_duration`）。
- 同一聚类累计 3 条反馈，系统在单独的 git 工作区起草对 skill 的最小修改，用同一个输入跑改前和改后并比较质检指标。改善了才开 GitHub PR，**只有人工合并后才生效**。
- 每个任务和工作流运行都记录 `skill_version` 和 `skill_commit`。

### 云上 GPU

- **EC2 优先**：新的、紧缺的 GPU（g6e、g7、g7e）跑在平台自己启停的 EC2 上，SageMaker 只用于 g5、g4dn 这类容量充足的机型。原因是 SageMaker 在孟买连续 5 次拿不到 g7e。
- 有任务才开机，每个模块最多一台。按价格先试按需、再试 Spot，换可用区重试。Spot 被回收时，任务退回队列。
- 空闲 15 分钟自动关机并终止，开机 4 小时强制关机，不留资源。
- 机器没有 SSH 密钥和入站端口，用最小权限角色 `evp-gpu-worker`。

| 模块 | 区域 | 实测机型 | 从 0 冷启动 | 已开机时 |
|---|---|---|---|---|
| 图像 | us-east-1 | Spot g7.2xlarge | 8.4 分钟 | 一张 71 秒 |
| 视频 | ap-south-1（按 MiniMax H3 许可证的地区限制） | Spot g7e.4xlarge | 12.5 分钟 | 一条约 52 秒 |
| 音乐 | us-east-1 | 按需 g5.2xlarge | 9 分钟 | 4 分钟纯音乐约 3 分钟 |
| 数字人 | us-east-1 | Spot g7e.4xlarge | 13 分钟 | 480P 快速每秒视频约 27 秒（90 秒口播自动分 2 段，约 40 分钟）；竖屏 9:16 480P 约 24 秒 |
| 图生 3D | us-east-1 | g7.2xlarge | 约 6 分钟 | 一个模型约 14 秒 |

## 平台能力的样例

| 样例 | 能力 | 预览 |
|---|---|---|
| [examples/canvas-agents-prefill-decode/](examples/canvas-agents-prefill-decode/) | 讲解视频（Canvas sub-agent 流程）：横屏，LLM 推理的 Prefill 和 Decode，58.6 秒；12 条带出处的事实、19 个关键词对齐、样张人工意见前后对比、评估报告、新旧流程对比 | <img src="examples/canvas-agents-prefill-decode/poster.jpg" width="280"> |
| [examples/llm-prefill-decode/](examples/llm-prefill-decode/) | 讲解视频（旧 Canvas 流程）：竖屏，LLM 推理的 Prefill 与 Decode，100 秒 | <img src="examples/llm-prefill-decode/output/poster.jpg" width="180"> |
| [examples/sushi-8-places/](examples/sushi-8-places/) | 讲解视频 + 自定义背景：横屏，苏轼一生停留的 8 个地方，北宋地图背景，古琴配乐 | <img src="examples/sushi-8-places/output/poster.jpg" width="280"> |
| [server/app/previs/examples/four_stroke/](server/app/previs/examples/four_stroke/) | 3D 白模预演：四冲程发动机，镜头按旁白卡点（[实测](docs/PREVIS_CONTRACT.md)） | <img src="docs/media/previs/real-916-final.jpg" width="280"> |
| [docs/MESH.md](docs/MESH.md) | 图生 3D：Qwen-Image 概念图 → Hunyuan3D-2mini → 放进 3D 布景 | <img src="docs/media/previs/mesh_cat_in_set.jpg" width="280"> |
| [examples/avatar/](examples/avatar/) | 数字人口播：InfiniteTalk / LongCat，横屏、竖屏、90 秒自动分段；工作流「商品口播」成片 | <img src="examples/avatar/wf_product_pitch_milk_sheet.jpg" width="280"> |

## 能力路线图

| 阶段 | 内容 | 状态 |
|---|---|---|
| 1 | 基础版 skill + 工作室（工作台、作品详情、作品集、任务中心） | 已完成 |
| 2 | 云端生成：图像、视频、音乐，自管 EC2 GPU，闲置自动终止；接入工作室 | 已完成 |
| 2b | 数字人：InfiniteTalk / LongCat 口播视频，数字人页面、工作流节点和「商品口播」模板 | 已完成（实测见 [docs/AVATAR.md](docs/AVATAR.md)） |
| 3 | 工作流编排 + Agent 生成工作流 | 已完成：节点库、校验、缓存、人工审核、Agent 生成和改图、模板、工作流页面 |
| 4 | 进阶界面：对话创作、引导创作、拖拽工作流编辑器 + 候选数、素材库与项目、任务中心与通知、设置 | 已完成（[PR #19](https://github.com/liangruibupt/explainer_video_platform/pull/19)，真实 GPU 验收：对话出图、模板出 MV 并选候选、编辑器改参数重跑）。还没做：深色主题的样式；按模块统计成本要先在付款账户激活 `project` / `module` 成本分配标签 |
| 5 | 差评驱动的 skill 自动改进（以 PR 形式提交，人工批准） | 已完成：不满意按钮、快照与质检、Opus 分析、聚类、起草 PR、改前改后对比（实测见 [docs/DESIGN.md](docs/DESIGN.md) 第 8 节） |
| 6 | 3D 白模预演：参数化 / 图生 3D 资产、按旁白卡点的镜头、逐镜头检查和渲染 | 已完成，见 [docs/PREVIS_CONTRACT.md](docs/PREVIS_CONTRACT.md)、图生 3D 实测见 [docs/MESH.md](docs/MESH.md) |
| 7 | Canvas sub-agent 流程：联网检索、按词级时间设计分镜、样张与设计约定（可人工确认）、并行自查 sub-agent、统一检查、自动评估 | 已完成（[PR #57](https://github.com/liangruibupt/explainer_video_platform/pull/57)，见 [docs/CANVAS_AGENTS.md](docs/CANVAS_AGENTS.md)）。5 个题目的新旧流程盲评已完成（[结果](docs/CANVAS_AGENTS.md#为什么分成两种盲评2026-12-04)）；据此分成快速 / 精细两种模式、12 个画风预置（来自 awesome-opus5-5-videos 和 video-shotcraft，[docs/CANVAS_PRESETS.md](docs/CANVAS_PRESETS.md)）、精细模式设计步骤提速，见 feat/canvas-modes 的 PR |
| 8 | Cinematic 3D 网站：任意主题 + 可选 CC / 自有模型 → 滚动叙事的静态网站；模型导入与许可证、规划、运行时与场景 kit、并行写节、统一检查、评估、录屏、S3 + CloudFront 部署（人工） | 已完成（[PR #59](https://github.com/liangruibupt/explainer_video_platform/pull/59)），见 [docs/SITE.md](docs/SITE.md) |

## 目录

| 路径 | 内容 |
|---|---|
| [skills/explainer-video-pipeline/](skills/explainer-video-pipeline/) | 基础版 skill：`SKILL.md`、脚本、示例 |
| [server/](server/)、[web/](web/) | 工作室：FastAPI 后端，React 前端 |
| [server/app/canvas/](server/app/canvas/) | Canvas 两种模式：检索、分镜与关键词、快速模式（`fast.py`）、样张与设计约定、并行 sub-agent、统一检查、评估 |
| [server/app/canvas/presets/](server/app/canvas/presets/) | 12 个画风预置：预置定义、缓存的 `style.json` + `kit.js`、预览图、生成脚本 `build_kits.py` |
| [server/app/site/](server/app/site/) | 3D 网站：模型导入与优化、规划、运行时（three 0.178.0 vendored）和场景 kit、设计与风格预置、并行写节、统一检查、评估、流水线、接口、部署、录屏 |
| [server/app/previs/](server/app/previs/) | 3D 白模预演：规划、参数化资产构建、镜头编译和检查、Remotion 工程 |
| [infra/gpu_ec2/](infra/gpu_ec2/) | EC2 GPU 后端：模块配置、worker、控制脚本、最小权限角色脚本 |
| [infra/image/](infra/image/)、[infra/video/](infra/video/)、[infra/music/](infra/music/) | 三个模块的推理容器；SageMaker 部署脚本作为 g5/g4dn 的备用方案 |
| [infra/avatar/](infra/avatar/) | 数字人模块：一个镜像两个模型（InfiniteTalk、LongCat），权重拷贝、构建机、测评脚本 |
| [infra/mesh/](infra/mesh/)、[infra/previs/](infra/previs/) | 图生 3D 容器、构建机、权重；3D 渲染的共享 Node 依赖和基准测试 |
| [infra/site/](infra/site/) | 3D 网站的 Node 依赖（gltf-transform、meshoptimizer、sharp，钉版本）和安装脚本、GLB 处理脚本 `glb_tool.mjs` |
| [infra/motion/](infra/motion/) | 动效编辑器的安装脚本 |
| [infra/websearch/](infra/websearch/) | 联网检索：AgentCore Gateway + Web Search 的建立脚本（$7 / 1000 次查询） |
| [infra/budget/](infra/budget/) | AWS 成本告警配置 |
| [examples/](examples/) | 样例作品和数字人测试结果 |
| [docs/STUDIO.md](docs/STUDIO.md) | 工作室的功能、制作步骤、接口和运行方式 |
| [docs/DESIGN.md](docs/DESIGN.md) | 平台总体设计：架构、GPU 后端选择、工作流、对话创作、自我改进、阶段与验收 |
| [docs/CANVAS_AGENTS.md](docs/CANVAS_AGENTS.md) | Canvas 两种模式：盲评结果、快速 / 精细的做法和实测；sub-agent 流程的设计、步骤、工具循环、人工确认、检索、评估 |
| [docs/CANVAS_PRESETS.md](docs/CANVAS_PRESETS.md) | 画风预置：12 个预置的预览、来源与许可、怎么选、缓存 kit 的格式和生成 |
| [docs/SITE.md](docs/SITE.md) | 3D 网站：流程、模型和许可证、规划、运行时、风格预置、评估、预览、部署、录屏、验收 |
| [docs/WORKFLOW.md](docs/WORKFLOW.md) | 工作流：格式、节点、编排器、缓存、审核、候选数、Agent 生成、接口和实测 |
| [docs/IMAGE.md](docs/IMAGE.md)、[docs/VIDEO.md](docs/VIDEO.md)、[docs/MUSIC.md](docs/MUSIC.md)、[docs/AVATAR.md](docs/AVATAR.md)、[docs/MESH.md](docs/MESH.md) | 各生成模块的设计和实测数据 |
| [docs/REMOTION_CONTRACT.md](docs/REMOTION_CONTRACT.md)、[docs/PREVIS_CONTRACT.md](docs/PREVIS_CONTRACT.md)、[docs/MOTION_ASSIST_CONTRACT.md](docs/MOTION_ASSIST_CONTRACT.md)、[docs/REVOICE_CONTRACT.md](docs/REVOICE_CONTRACT.md)、[docs/AVATAR_CONTRACT.md](docs/AVATAR_CONTRACT.md)、[docs/PHASE4_CONTRACTS.md](docs/PHASE4_CONTRACTS.md)、[docs/PHASE5_CONTRACTS.md](docs/PHASE5_CONTRACTS.md)、[docs/CANVAS_AGENTS_CONTRACT.md](docs/CANVAS_AGENTS_CONTRACT.md)、[docs/CANVAS_MODES_CONTRACT.md](docs/CANVAS_MODES_CONTRACT.md)、[docs/SITE_CONTRACT.md](docs/SITE_CONTRACT.md) | 各功能并行开发时的接口约定 |

## 来源

基础版由 [beyond-text-frontier-model-showcase](https://github.com/liangruibupt/beyond-text-frontier-model-showcase) 里 roadster2 讲解视频的制作过程沉淀而来。

## 许可证

本仓库代码使用 [MIT](LICENSE) 许可证。

平台调用的模型各有自己的许可证，本平台按个人、非商用用途设计：
- 图像模型 Qwen-Image 2.1：Qwen Research License，限制商用。
- 音乐模型 YuE2-3B：CC BY-NC 4.0，限制商用。
- 视频模型 MiniMax H3：MiniMax H3 Community License，授权地区不包括欧盟、英国、韩国和美国。
- 数字人模型 InfiniteTalk、Wan2.1：Apache-2.0；LongCat-Video-Avatar：MIT；4 步 lightx2v LoRA 的仓库没有写许可证，本项目只做个人、非商业使用。人像必须是本人、已同意的他人或 AI 生成的虚构人物；输出不加水印。
- 图生 3D 模型 Hunyuan3D-2mini：[Tencent Hunyuan 3D 2.0 Community License](https://huggingface.co/tencent/Hunyuan3D-2/blob/main/LICENSE.txt)，授权地区不包括欧盟、英国和韩国。

详见 [设计文档](docs/DESIGN.md) 第 3 节和 [docs/VIDEO.md](docs/VIDEO.md)。MIT 只覆盖本仓库的代码，不改变这些模型的许可条款。
