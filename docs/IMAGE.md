# 图像模块

图像由 Microsoft Foundry 上的模型生成，`server/app/image.py` 是客户端。总体方案见 [DESIGN.md](DESIGN.md) 第 3 节，迁移的需求见 [FOUNDRY_MEDIA.md](FOUNDRY_MEDIA.md)。不再有 GPU 实例或 SageMaker 端点（原来的 Qwen-Image 2.1 自部署方案已于 2026-12-23 下线）。

## 1. 在讲解视频里用来做什么

讲解视频的画面由 Opus 写的 Canvas 代码绘制，图像模块不替代它，只补上 Canvas 画不好的部分：

| 用途 | 例子 | 生成方式 |
|---|---|---|
| 整段背景 | 宋代山水长卷、机房、星空 | 文生图，与画面同比例 |
| 插图 | 苏轼画像、东坡书院、GPU 芯片外观 | 文生图 |
| 透明贴图 | 图标、人物、器物，叠在图表上 | 文生透明 PNG（RGBA） |
| 改图 | 统一几张插图的画风、换背景 | 带参考图编辑，最多 10 张参考图 |

接入工作室的方式：分镜里每段可以带一个可选的 `images` 列表（用途、提示词、比例、是否透明）。生成好的图片和[苏轼示例](../examples/sushi-8-places/)的地图背景走同一条路：以 data URL 放进页面，绘制代码通过 `T.img[id]` 使用。背景图仍由页面外壳在每帧最底层画好。

## 2. 模型

`gpt-image-2.6-sunburst`，通过 Microsoft Foundry 调用。部署名默认等于模型名，可用 `EVP_IMAGE_MODEL` 改。

## 3. 配置和认证

只用无密钥认证：`DefaultAzureCredential`。本机先 `az login`；工作室部署的机器用它自己的托管身份。没有 API key，也没有 key 回退。

| 环境变量 | 含义 |
|---|---|
| `EVP_FOUNDRY_IMAGE_RESOURCE` | 托管图像部署的 Foundry 资源名（只放在环境里，不写进仓库） |
| `EVP_IMAGE_MODEL` | 图像部署名，默认 `gpt-image-2.6-sunburst` |

缺少环境变量时 `image.status()` 返回 `state: "unavailable"` 和 `error`，其余页面不受影响。

## 4. 接口

`image.generate(prompt, ratio="16:9", mode="t2i", seed=42, steps=40, n=1, timeout=2400, on_wait=None) -> list[bytes]`，返回 PNG。

- `mode`：`t2i` 文生图；`rgba` 透明背景；`edit` 带参考图编辑。
- 尺寸：宽高都要能被 16 整除，16:9 → 1920x1088 裁成 1920x1080，9:16 → 1088x1920 裁成 1080x1920，1:1 → 1440x1440。
- `steps` 接受但忽略；`seed` 只在接口支持时传。
- 限速：每分钟 1 次请求。遇到 429 按 `Retry-After`（没有就等 60 秒）重试，总时长受 `timeout` 限制。等待期间会调用 `on_wait(秒数)`。
- `status()` 保持原来的字段（`deployed`、`state`、`instances`、`desired`、`instance_type`），并带 `backend: "foundry"`；配置好时 `state` 是 `ready`，没有「启动中」「已缩到 0」这些阶段。

## 5. 工作室里的变化

- 「图像」页：提示词、比例、透明背景、参考图、张数、seed；页面顶部只显示服务是否可用，没有 GPU 冷启动。
- 讲解视频管线的可选「生成插图」步骤在写分镜之后、写绘制代码之前；服务不可用时自动跳过，某张图失败只会让那一段不用图。
- 测试：`server/tests/foundry/` 用 mock 的 HTTP 和凭证，不联网。
