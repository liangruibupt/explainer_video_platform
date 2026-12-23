# 视频模块

视频由 Microsoft Foundry 上的 fal 模型生成，`server/app/video.py` 是客户端。迁移的需求见 [FOUNDRY_MEDIA.md](FOUNDRY_MEDIA.md)。不再有 GPU 实例或 SageMaker 端点（原来的 MiniMax H3 自部署方案已于 2026-12-23 下线）。

## 1. 在讲解视频里用来做什么

画面主体仍然是 Opus 写的 Canvas 动画。视频模型只用来生成少数几个 5 秒左右的实拍感镜头，例如：
- 西湖的湖面
- 江上的渔舟
- 机房里一排闪灯的服务器

分镜里给某一段加上可选的 `clip` 字段，写明提示词、时长、比例，以及可选的首帧图。首帧图可以先用图像模块生成。生成的片子作为这一段的背景层，Canvas 在上面叠字和标注。

视频自带声音时，混音会去掉这条音轨，只保留旁白、背景音乐和音效。

## 2. 模型

每次请求二选一（`model` 参数，空则用 `EVP_VIDEO_MODEL`）：

| 部署名 | 说明 |
|---|---|
| `Fal-MiniMax-H3-Max`（默认） | 时长 0.92–15 秒；`short_edge` 映射成 480P / 768P / 1080P；画幅来自首帧图或默认值；关闭 prompt 扩写 |
| `Fal-Kling-V3-Pro` | 时长取整数 3–15 秒；画幅 16:9 / 9:16 / 1:1；原生带音频 |

## 3. 配置和认证

只用无密钥认证：`DefaultAzureCredential`。本机先 `az login`；工作室部署的机器用它自己的托管身份。没有 API key。

| 环境变量 | 含义 |
|---|---|
| `EVP_FOUNDRY_VIDEO_RESOURCE` | 托管视频部署的 Foundry 资源名（只放在环境里，不写进仓库） |
| `EVP_VIDEO_MODEL` | 默认视频部署，`Fal-MiniMax-H3-Max` 或 `Fal-Kling-V3-Pro` |

缺少环境变量时 `video.status()` 返回 `state: "unavailable"` 和 `error`。

## 4. 接口

`video.generate(prompt, aspect="16:9", short_edge=768, duration=5.0, seed=7, first_frame=None, timeout=3600, on_wait=None, model=None) -> bytes`，返回 MP4。

- `first_frame`（PNG 字节）切换到图生视频，以 data URL 发送。
- 流程：提交任务拿到 `request_id`，轮询状态直到完成，取结果里的视频地址并下载。等待期间调用 `on_wait(秒数)`。
- `status()` 带 `backend: "foundry"`，`state` 是 `ready` 或 `unavailable`；没有冷启动阶段。
- 测试在 `server/tests/foundry/`，mock 掉 HTTP 和凭证，不联网。

## 5. 待定

- 默认分辨率：768p 还是 480p（480p 更便宜更快，但放大到 1080p 后较软）。
- 是否需要参考图生视频（人物或物品保持一致）。
