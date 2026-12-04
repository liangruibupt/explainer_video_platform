# 示例：LLM 推理的 Prefill 和 Decode（Canvas sub-agent 流程）

验收任务 `20261204-074348-437821`（2026-12-04），在工作室里提交：主题「LLM 推理的 Prefill 和 Decode」，60 秒，16:9，逐字字幕，合成垫乐，渲染方式 Canvas，勾选「样张需人工确认」。流程说明见 [docs/CANVAS_AGENTS.md](../../docs/CANVAS_AGENTS.md)。

| | |
|---|---|
| 成片 | [final.mp4](final.mp4)，58.6 秒，6 段，1920×1080，30 fps；封面 [poster.jpg](poster.jpg) |
| 检索 | [research/facts.json](research/facts.json)：4 个检索词，12 条带来源的事实 |
| 分镜 | [scenes.json](scenes.json)（旁白、画面、关键词 beats、引用的事实）；[beats.json](beats.json)：19 个关键词全部对齐到帧 |
| 设计约定 | [design/style.json](design/style.json)、共用画法库 [design/kit.js](design/kit.js)、[design/sample.json](design/sample.json)（样张选了 `engineering_fixes`，人工意见也记在这里） |
| sub-agent | [agents/g0.json](agents/g0.json)、[agents/g1.json](agents/g1.json)：每组的轮数、工具调用、用量和日志 |
| 统一检查 | [review/final.json](review/final.json)：0 个 error |
| 评估 | [eval/report.md](eval/report.md)：必须项全部通过，建议项 1 项未过 |
| 绘制代码 | [index.html](index.html)：6 段的 `draw()` + kit，就是逐帧渲染用的页面 |
| 运行记录 | [job.json](job.json)、[pipeline.log](pipeline.log) |

## 成片抽帧

![成片 8 帧](job1_frames.jpg)

## 样张：人工意见前后

第一版样张（Opus 自己检查了 2 轮，剩 2 个 error：第四个时间块没有标签、播放头穿过文字；下半部分长时间空白）：

![样张第一版](sample_before.jpg)

意见原文：「时间轴上第四个橙色块没有 P4 标签，补上。播放头竖线不要穿过块上的文字（画在块的上方或下方）。时间轴只占左半宽、字号偏小：请把时间轴放大到安全区宽度的 85% 左右，块上文字至少用 label 档。第 0.4–0.7 段下半部分长时间空白：分离部署的图从一开始就淡淡地占位，到节拍再点亮。“吞吐不会自动提升”在节拍到来前不要出现，到节拍再弹出。」

重做后（第 1 轮 1 个 error，第 2 轮 0 个），这一版通过：

![样张重做后](sample_after.jpg)

## 各步骤耗时

| 检索 | 分镜 | 旁白 | 词级时间 | 样张（2 轮） | 人工确认 + 按意见重做 | sub-agent | 统一检查 | 渲染 | 合成 | 评估 |
|---|---|---|---|---|---|---|---|---|---|---|
| 25 秒 | 34 秒 | 2 秒 | 23 秒 | 505 秒 | 403 秒（重做约 347 秒） | 201 秒 | 16 秒 | 103 秒 | 12 秒 | 6 秒 |

sub-agent：g0（`title_card`、`prefill_phase`、`decode_phase`）5 轮 8 次工具调用 201 秒；g1（`bottleneck_metrics`、`recap`）2 轮 4 次 105 秒，两组同时跑。

## 费用（Bedrock，估算）

sub-agent 的用量有记录：输出 3.2 万 token，缓存写 14.0 万、缓存读 12.8 万 token，约 1.74 美元（按 $5/M 输入、$25/M 输出、缓存写 1.25 倍、缓存读 0.1 倍）。其余调用按输出大小估：样张和重做约 1.13 美元，统一检查约 0.2 美元，检索 + 分镜约 0.27 美元，联网检索 4 次约 0.03 美元。合计约 3.3 美元。

## 评估

| 检查项 | 结果 | 实测 |
|---|---|---|
| 音画时长一致 | ✅ | 差 0.04 秒 |
| 总帧数 | ✅ | 1758 = 1758 |
| 无回退分镜 | ✅ | 0 |
| 旁白响度 | ✅ | −22.6 dBFS |
| 垫乐响度（句间） | ✅ | −24.3 dBFS |
| 长时间静止画面 | ❌ | 4.0 秒（标题卡开头「AI 正在打字」那一段） |
| 关键词处有动作 | ✅ | 16/19 |
| 字幕覆盖率 | ✅ | 100% |
| 统一检查剩余错误 | ✅ | 0 |

## 和旧流程对比

同一主题用旧流程（`EVP_CANVAS_AGENTS=0`，每段单独一次 Opus 写 `draw()`）跑了一次，成片 46.0 秒：

![旧流程 vs 新流程](old_vs_new.jpg)

旧流程每段的标题位置和字号各不相同（居中、左对齐、很小的标题都有），配色和面板样式也不统一；新流程每段用同一个 kit 画标题、面板、芯片和时间块，看起来是同一个视频。

## 重新生成

```bash
scripts/studio.sh start
```

在工作台填同样的主题和选项，勾选「样张需人工确认」。每次生成的分镜和画面都会不同。
