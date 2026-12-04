# Canvas 渲染：sub-agent 并行分镜

`renderer: "html"`（工作台的「Canvas」）现在默认走这个流程。接口和文件格式见 [CANVAS_AGENTS_CONTRACT.md](CANVAS_AGENTS_CONTRACT.md)，代码在 `server/app/canvas/`。关掉它：启动服务前设 `EVP_CANVAS_AGENTS=0`，回到旧流程（每段单独一次 Opus 写 `draw()`）。

## 为什么改

旧流程里，每一段的绘制代码由一次独立的 Opus 调用写成，各段之间互不知道对方长什么样：标题有的居中有的靠左，字号、配色、面板样式每段不同；动画按「进度 p」排时间，和旁白里说到某个词的时刻对不上；写完没有人看画面，重叠、出界、压字幕只能在成片里发现。

新流程按做讲解视频的顺序来：

需求 → 理解 + 联网检索 → 配音 → 按配音时长设计分镜 → 样张 → 定稿 → 多个 sub-agent 并行、每个 2–3 个分镜 → 统一检查、渲染 → 话音同步 → 评估 → 成片

在这个顺序上加了四件事：

1. **先有词级时间再写代码。** 旁白合成、Whisper 对齐之后才写绘制代码，每个关键词（beat）已经换算成段内帧号，代码用 `T.k.beatAt(词)` 让画面在说到这个词时变化。
2. **设计约定 + 共用画法库。** 样张这一步除了一段样张代码，还产出 `style.json`（配色、字号、字幕安全区、转场规则、母题）和 `kit.js`（标题、面板、箭头、缓动、进出场、母题图形等函数）。所有段落都调用同一个 kit，所以看起来是一个视频。
3. **会自查的 sub-agent。** 每个 sub-agent 是一个 Bedrock 工具调用循环：写代码、静态检查、自己截图看、改，满意了再提交。
4. **跨组统一检查。** 全片总览图 + 组与组交界处的帧，一次 Opus 看图找风格不一致、重叠、出界、交界跳变，问题交回原来的 sub-agent 接着同一段对话改。

## 流程

```mermaid
flowchart TD
  A[需求：主题 / brief / 时长 / 画幅] --> R[research<br/>Opus 写检索词 → AgentCore Web Search 并行检索<br/>→ Opus 只留有出处的事实 facts.json]
  R --> S[storyboard<br/>Opus 写旁白、画面、关键词 beats、layout_hint]
  S --> N[narrate<br/>Polly 合成，实测时长 → durations.json]
  S -. 并行 .-> M[插图 / 视频镜头 / AI 音乐<br/>（可选，GPU）]
  N --> C[captions<br/>Whisper 字级时间 words.json → beats.json]
  C --> D[design<br/>① style.json + kit.js<br/>② 样张 draw()<br/>静帧 + Opus 看图，≤2 轮]
  M --> D
  D --> H{sample_review<br/>人工确认？}
  H -- 带意见重做 ≤3 次 --> D
  H -- 通过 / 未开启 --> W
  subgraph W[scene_agents：最多 4 组同时跑]
    W1[sub-agent g0<br/>2–3 段] 
    W2[sub-agent g1<br/>2–3 段]
    W3[sub-agent g2<br/>…]
  end
  W --> V[review<br/>总览图 + 交界帧 → Opus 看图]
  V -- error 交回原 sub-agent 改 1 轮 --> W
  V --> X[sfx / mix → capture 逐帧渲染 index.html<br/>→ compose FFmpeg + 字幕]
  X --> E[evaluate<br/>eval/report.md]
```

## 步骤

| 步骤 | 输入 | 做法 | 写出 |
|---|---|---|---|
| 理解需求 + 联网检索 | 主题、brief | 一次 Opus 写 ≤4 个检索词（brief 里的网址也当检索词），并行检索，再一次 Opus 只留检索结果里写明的事实，最多 12 条，每条带 URL | `research/facts.json` |
| 写文稿和分镜 | facts | 一次 Opus。每段 1–4 个 beat：`word` 必须是旁白里的原词（不是的丢掉），`cue` 是那时画面出现什么。数字只能来自事实或常识 | `scenes.json` |
| 合成旁白 | 分镜 | Polly，每段帧数 = 真实语音长度 + 前后留白 | `durations.json`、`narration.wav` |
| 词级时间 | 旁白 | Whisper 字级时间映射到原文；每个 beat 找到第一次出现的位置，换成段内帧号 | `words.json`、`beats.json` |
| 样张与设计约定 | 全部分镜 + beats | 选信息最多的中间段做样张。第一次 Opus 写 style.json + kit.js（kit 限 320 行 / 15000 字符），第二次在定好的 kit 上写样张 `draw()`。kit 先过一个探针页面（每个函数都存在、`enter/exit` 符合转场规则、`wrap` 不丢字…），再渲染 5 张 + 每个 beat 后一张静帧给 Opus 看。有 error 改一轮：kit 有问题两步都重来，否则只重写 `draw()`。单次输出超长时用更紧的预算重试一次 | `design/*`、`scenes_code/<样张>.js` |
| 人工确认样张（可选） | 样张静帧 | 任务停在「等待确认」，作品页显示静帧、配色、母题；通过，或写意见重做（意见优先级最高，最多 3 次） | `design/decision.json` |
| sub-agent 并行写分镜代码 | style、kit、样张代码、全部分镜 | 除样张外的段落按帧数分成相邻的 2–3 段一组，每组一个 sub-agent | `scenes_code/*.js`、`agents/g<k>.json` |
| 统一检查 | 所有代码 | 每段 p=0.5、0.95，加每个组交界的前一段末帧和后一段第 14 帧，拼成总览图，一次 Opus 看图。有 error 的段交回原 sub-agent（样张段新建一个），改完再检查一次，每段留 error 少的版本 | `review/global.json`、`review/final.json` |
| 渲染 | 最终代码 | 所有段落装进一个 `index.html`，Playwright 逐帧截图，同时记下 `draw()` 抛错的帧（那些帧显示标题卡） | `silent.mp4`、`capture_errors.json` |
| 合成 | 画面、混音、字幕 | FFmpeg，字幕开着时烧入逐字字幕 | `final.mp4`、`poster.jpg` |
| 评估 | 任务目录 | 见下面「评估」 | `eval/report.json`、`eval/report.md` |

## sub-agent 的工具循环

每个 sub-agent 的系统提示里有：`draw()` 的约定（签名、禁用的 API、字幕区、p=0.6 前文字全部出现）、style.json、kit API 和 kit.js 源码、样张代码（照它的样子和密度）、整片分镜（知道前后段讲什么）；用户消息里是它自己那几段的旁白、画面、beats（帧号）、引用的事实。

三个工具（Bedrock `converse` + `toolConfig`，系统提示和历史消息带缓存点，多个 sub-agent 共享同一段缓存前缀）：

| 工具 | 作用 |
|---|---|
| `check_code {scene_id, code}` | 静态检查：签名、`Math.random`/`Date`/定时器/DOM 等禁用 API、`node --check` |
| `render_stills {scene_id, code, at}` | 只装这一段的页面，按进度值渲染 ≤6 张静帧（JPEG，长边 960）给模型看，附 `draw()` 报错。每段每轮最多 4 次 |
| `submit {scene_id, code?}` | 交卷。只有静态检查干净、并且渲染过一次没有报错的代码才收；不带 code 时交最后一次渲染的代码 |

一次运行最多 14 轮，修改最多 6 轮。单轮回复上限 32000 token，提示词要求每轮最多给两段写代码；万一超长，那一轮作废，提示它每轮只写一段，接着跑（以前会让整组都回退成标题卡）。没交卷的段用检查过的最好版本，什么都没有才用标题卡。一个 sub-agent 出错不影响其他组。

## 人工确认样张

工作台勾选「样张需人工确认」（只在 Canvas 渲染方式出现），或 `POST /api/jobs` 带 `"sample_review": true`。

![作品页的样张确认面板](media/canvas-agents/sample-review.jpg)

- 接口：`POST /api/jobs/{id}/sample-review`，`{"action": "approve" | "revise", "note": "…"}`；任务不在等待确认时返回 409。
- 带意见重做时，意见和上一版的 style/kit/代码一起交给 Opus，意见优先于其他所有要求；意见会累积（第二次重做也看得到第一次的意见）。
- 等待确认的任务不能删除。服务重启时，等待中的任务标成失败。
- 工作流里的 `explainer.video` 节点也有 `sample_review` 参数，见 [WORKFLOW.md](WORKFLOW.md)。

## 联网检索

用 Amazon Bedrock AgentCore 的 Web Search 工具，挂在 AgentCore Gateway `evp-websearch-gw`（us-east-1，IAM 入站认证）后面。服务端用 MCP streamable HTTP（JSON-RPC `initialize` → `tools/list` → `tools/call`），用默认 boto3 凭证做 SigV4 签名，不加新依赖。

- 创建：`infra/websearch/setup_gateway.py`（可重复运行），写 `data/websearch.json`。
- 网关地址按顺序取：环境变量 `EVP_WEBSEARCH_URL`、设置 `websearch.websearch_url`、`data/websearch.json`。都没有时用模型知识，步骤备注写「未配置联网检索」。
- 费用：每 1000 次检索 7 美元；一个任务 4 次，约 0.03 美元。

## 评估

| 检查 | 级别 | 做法 |
|---|---|---|
| 音画时长一致 | 必须 | `silent.mp4` 画面和 `narration_bgm.wav` 差 ≤ 0.1 秒 |
| 总帧数 | 必须 | `silent.mp4` 帧数 = `durations.json` 之和 |
| 无回退分镜 | 必须 | 每段都有自己的代码，`capture_errors.json` 为空 |
| 旁白响度 | 建议 | 有声片段 RMS −30 ~ −14 dBFS |
| 垫乐响度（句间） | 建议 | 句与句之间只有音乐的片段 −45 ~ −20 dBFS（避开曲库曲目开头 1.5 秒淡入、结尾 3 秒淡出） |
| 长时间静止画面 | 建议 | 每秒 6 帧采样，同一段里连续不动的时间 ≤ 3 秒 |
| 关键词处有动作 | 建议 | beat 前 6 帧和后 10 帧（字幕区以上）有变化的比例 ≥ 70 % |
| 字幕覆盖率 | 建议 | `words.json` 覆盖旁白 ≥ 95 % 的字 |
| 统一检查剩余错误 | 参考 | `review/final.json` 的 `errors_left` |

## 任务目录里的文件

| 路径 | 内容 |
|---|---|
| `research/facts.json` | 检索词、摘要、事实（带来源）、受众、讲解角度 |
| `scenes.json`、`beats.json` | 分镜；关键词 → 段内帧号 |
| `design/style.json`、`design/kit.js` | 设计约定、共用画法库 |
| `design/sample.json`、`design/sample_*.png`、`design/sample_sheet.jpg` | 样张段、每轮 error 数、人工意见、静帧 |
| `scenes_code/<段id>.js` | 每段最终的 `draw()` |
| `agents/g<k>.json` | 每组 sub-agent：段落、轮数、工具调用、用量、每段状态、日志 |
| `review/sheet.jpg`、`review/global.json`、`review/final.json` | 统一检查的总览图、问题、最终保留哪个版本 |
| `index.html` | 逐帧渲染用的完整页面 |
| `capture_errors.json` | 渲染时 `draw()` 抛错的段和帧数 |
| `eval/report.md` | 评估表 |

## 实测（2026-12-04）

两个任务都在 `127.0.0.1:8799` 的验收服务上跑（独立数据目录），Opus 5.5 on Bedrock，没有用 GPU。

| | 任务 1：LLM 推理的 Prefill 和 Decode | 任务 2：为什么天空是蓝色的：瑞利散射 |
|---|---|---|
| 设置 | 60 秒、16:9、合成垫乐、样张需人工确认 | 45 秒、9:16、古琴、不确认 |
| 成片 | 58.6 秒，6 段 | 43.8 秒，6 段 |
| 检索 | 4 次，12 条事实 | 4 次，12 条事实 |
| 关键词对齐 | 19/19 | 19/19 |
| 样张 | `engineering_fixes`，2 轮（4 → 2 个 error）；按人工意见重做一次（1 → 0） | `sunset_and_clouds`，2 轮，剩 4 个 error |
| sub-agent | 2 组：g0 3 段 5 轮 8 次工具调用 201 秒；g1 2 段 2 轮 4 次 105 秒 | 2 组：g0 3 段 3 轮 9 次 152 秒；g1 2 段 3 轮 5 次 136 秒 |
| 统一检查 | 0 个 error | 2 个 error（都在样张段），新建一个 sub-agent（3 轮对话、3 次工具调用）改完，复查 0 个 error |
| 评估 | 必须项全过；建议项「长时间静止」未过（标题卡 4.0 秒） | 9/9 全过 |
| 总用时 | 1330 秒（其中人工确认和重做 403 秒） | 1027 秒 |
| Bedrock 费用（估） | 约 3.3 美元（sub-agent 实测 1.74） | 约 3.2 美元（sub-agent 实测 2.07） |

各步骤用时（秒）：

| 任务 | 检索 | 分镜 | 旁白 | 词级时间 | 样张 | 人工确认 | sub-agent | 统一检查 | 渲染 | 合成 | 评估 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | 25 | 34 | 2 | 23 | 505 | 403 | 201 | 16 | 103 | 12 | 6 |
| 2 | 20 | 31 | 1 | 45 | 508 | — | 152 | 161 | 92 | 10 | 5 |

费用怎么算：sub-agent 的 token 用量记录在 `agents/g*.json`（按 $5/M 输入、$25/M 输出、缓存写 1.25 倍、缓存读 0.1 倍）；其余调用没有记用量，按输出大小估。样张是最慢的一步（约 8.5 分钟：第 1 轮两次 Opus 写 kit 和样张，第 2 轮 kit 没问题只重写样张，共 3 次写代码 + 2 次看图）。

任务 1 的样张，人工意见前后（意见原文在[示例](../examples/canvas-agents-prefill-decode/)里）：

![样张第一版](media/canvas-agents/acc_sample_before.jpg)

![按意见重做后](media/canvas-agents/acc_sample_after.jpg)

任务 1 成片抽帧：

![任务 1 成片 8 帧](media/canvas-agents/acc_job1_frames.jpg)

任务 2 成片抽帧（竖屏）：

![任务 2 成片 8 帧](media/canvas-agents/acc_job2_frames.jpg)

任务 1 统一检查用的总览图（每段 p=0.5、0.95 和组交界帧）：

![统一检查总览图](media/canvas-agents/acc_job1_review_sheet.jpg)

完整产物（成片、style.json、kit.js、每组 sub-agent 记录、评估报告）在 [examples/canvas-agents-prefill-decode](../examples/canvas-agents-prefill-decode/)。

### 验收中发现并修掉的问题

- 样张原来是一次 Opus 调用同时写 style、kit 和样张代码（约 20 KB），两个任务都在 32000 token 处被截断、任务失败。改成两次调用，给 kit 定体积预算，截断时用更紧的预算重试一次。
- 第一次跑任务 1 时，sub-agent 第一轮就把三段代码一起写进一条回复，超过当时 12000 token 的单轮上限，整组报错，6 段里 5 段成了标题卡（评估的「无回退分镜」和渲染步骤的备注都抓到了）。单轮上限改成 32000，提示词限定每轮最多两段，超长时作废那一轮、提示改小步继续。重跑后 0 段回退。

## 新旧对比

同一主题「LLM 推理的 Prefill 和 Decode」，旧流程（`EVP_CANVAS_AGENTS=0`）成片 46.0 秒，写绘制代码 57 秒，整个任务约 3.2 分钟（191 秒）、Bedrock 约 0.6 美元（估）：

![旧流程 vs 新流程](media/canvas-agents/acc_old_vs_new.jpg)

| | 旧流程 | 新流程 |
|---|---|---|
| 风格一致性 | 每段各写各的：标题有居中、有靠左、有很小的；面板和配色不统一 | 同一个 kit 画标题、面板、芯片、时间块，配色有固定含义 |
| 和旁白同步 | 按进度 p 排时间 | 按关键词帧号，评估 16/19 个关键词处画面有变化 |
| 事实 | 模型自己的知识 | 12 条检索到的事实，带来源 |
| 写完有没有看画面 | 没有 | 样张 2 轮、每个 sub-agent 自己截图、统一检查一次 |
| 用时 / 费用 | 约 3.2 分钟 / 约 0.6 美元 | 约 15–17 分钟（不算人工确认）/ 约 3.2 美元 |

## 已知限制

- 慢：样张一步约 8.5 分钟，整片约 15–17 分钟（不算人工确认），旧流程约 3 分钟。费用约是旧流程的 5 倍。
- 只有 sub-agent 记录了 token 用量；检索、分镜、样张、统一检查的费用是估算。
- 竖屏时 kit 的标题过长会折行，可能只剩一个字在第二行（任务 2 的结尾段「一个原理，三种景象」）；统一检查没有把它判成 error。
- 「长时间静止」是建议项：标题卡这类开场段落仍可能停 3–4 秒。
- 统一检查一次看全片，段数很多时一张总览图里的格子会变小（超过 12 张静帧时拆成几张图，仍是一次调用）。
- 样式预设（一组可选的配色、字号、转场风格，`make_design(..., preset=...)` 已经能接收）在另一个分支里做，接入工作台之后再写进这里。

## 关掉

启动服务前设 `EVP_CANVAS_AGENTS=0`：Canvas 任务回到旧流程（写分镜 → 每段一次 Opus 写 `draw()` → 渲染），步骤列表也换回旧的；任务的 `job.json` 里 `canvas_agents` 记着跑的是哪个流程。remotion、previs3d 渲染方式不受影响。
