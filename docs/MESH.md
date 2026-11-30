# 图生 3D 模块（mesh）

用途：3D 白模预演（[PREVIS_CONTRACT.md](PREVIS_CONTRACT.md) 第 4.6 节）里的有机形体资产，比如动物、雕塑、植物。参数化建模做不好这类形状，就用一张概念图生成网格，再按真实尺寸放进素材库。机械、建筑这类规整的东西还是走参数化建模。

## 1. 流程

```
提示词 ──image.generate()（Qwen-Image，1:1）──▶ 概念图 ─┐
图片素材 ─────────────────────────────────────────────┴─▶ mesh.generate()（Hunyuan3D-2，GPU）
  ─▶ 原始 GLB（Hunyuan 自己的单位立方体）─▶ assets_build.normalize()（A：缩放到目标尺寸、落地、减面）─▶ 素材库 model
```

- 概念图提示词模板：「<提示词>。单个物体，纯白背景，三分之二侧视角，完整不裁切，无投影，画面中没有任何文字」。
- 默认只出几何（白模渲染时材质统一换成黏土色，用不到贴图）。`texture: true` 时再跑 Hunyuan3D-2 Paint，输出带 2048² 底色贴图的 GLB。
- 入口：`POST /api/assets/model/image3d`（后台任务）和工作流节点 `asset.image3d`，两者走同一个函数 `mesh_api.run_image3d()`。

## 2. 文件

| 文件 | 作用 |
|---|---|
| `infra/mesh/container/` | Dockerfile、适配层 `serve.py`（8080：`/ping`、`/invocations`）、导入检查 `check_imports.py`、`requirements.txt` |
| `infra/mesh/stage_weights.py` | HF → S3，固定 commit，逐个文件下载、上传、核对大小后删除（本机就能跑，最多占一个文件的磁盘） |
| `infra/mesh/builder.py` + `builder.sh` | 临时 x86 构建机（c7i.4xlarge，150 GB gp3，关机即终止，90 分钟硬上限），构建并推送 `evp/mesh:<tag>` |
| `infra/mesh/bench.py` | 从 0 实例实测：概念图（或固定图片）→ 依次跑各个用例，结果写 `data/mesh_smoke/results.json` |
| `infra/mesh/compare.py` | 对比两次 `bench.py` 的输出（用时、面数、显存、GLB 包围盒），超出 1% / 5% 时退出码 1 |
| `infra/mesh/set_still.py` | 把一个入库的模型放进一次性布景（可带四冲程发动机作比例参照），经 B 的编译检查后渲染一张静帧 |
| `infra/mesh/preview/render.sh` | 本机渲染 GLB 预览静帧（Remotion + `@remotion/three`，`--gl=swangle`） |
| `infra/mesh/iam/` | 本模块需要的两条内联策略（工作机、构建机） |
| `infra/gpu_ec2/modules/mesh.json` | GPU 工作机配置，格式同 `image.json` |
| `server/app/mesh.py` | 工作室客户端：`status()`、`generate(image, model, texture, seed, **kw) -> GLB` |
| `server/app/mesh_api.py` | HTTP 接口和后台任务（`data/mesh3d/<id>/`） |
| `server/app/mesh_node.py` | `asset.image3d` 节点，`register(NODES)` |

通用 worker（`infra/gpu_ec2/worker/**`）没有改动：结果里的 `glb_b64` 由 `outputs: {"glb_b64": "glb"}` 存成 `out/<id>.0.glb`。

## 3. 模型和权重

代码：Tencent-Hunyuan/Hunyuan3D-2@`f8db6309`（不 pip 安装，用 `PYTHONPATH` 引用，避免它的 setup.py 把 diffusers、transformers 顶到新版）。

权重：`s3://evp-models-747411437379-us-east-1/weights/hunyuan3d-2/9cd649ba6913f7a852e3286bad86bfa9a2d83dcf/`（tencent/Hunyuan3D-2 的 commit），34 个文件，23.35 GB，2026-11-25 从本机上传并逐个核对过大小，清单在 `_evp_manifest.json`。

| 目录 | 大小 | 用途 |
|---|---|---|
| `tencent/Hunyuan3D-2mini/hunyuan3d-dit-v2-mini/`（@`f90a0f7d`） | 3.8 GB | 形状 2mini（0.6B），fp16 safetensors |
| `tencent/Hunyuan3D-2/hunyuan3d-dit-v2-0/` | 4.9 GB | 形状 2.0（1.1B），fp16 safetensors |
| `tencent/Hunyuan3D-2/hunyuan3d-paint-v2-0-turbo/` | 10.3 GB | Paint 多视角扩散（turbo） |
| `tencent/Hunyuan3D-2/hunyuan3d-delight-v2-0/` | 4.3 GB | Paint 去光照 |

- 每个形状检查点里自带 VAE 和 DINOv2 条件编码器，不需要单独的 `vae-*` 目录。
- Paint 的 UNet 加载器（`hunyuanpaint/unet/modules.py`）只读 `diffusion_pytorch_model.bin`，所以拷的是 .bin（7.3 GB），没拷同目录的 .safetensors。
- 容器设 `HY3DGEN_MODELS=/opt/ml/model`，hy3dgen 的加载器直接在本地找到这些目录，不访问 HF（另外设了 `HF_HUB_OFFLINE=1`）。
- 背景去除用 rembg 的 u2net，`u2net.onnx` 在构建时下载进镜像（核对 md5），工作机不需要访问 GitHub。适配层显式 `rembg.new_session("u2net")`（`serve.make_rembg()`）：rembg 2.0.86 起默认模型改成 bria-rmbg（约 1 GB，第一次用时在线下载，许可证没有核对过），而 hy3dgen 自带的 `BackgroundRemover()` 不传模型名。启动时校验 u2net 文件的 md5 和会话实际用的路径，并把 rembg 的下载函数（`pooch.retrieve`）换成直接报错，所以工作机上绝不会下载模型。构建时也跑一遍 `make_rembg()`。

## 4. 镜像

当前 `evp/mesh:20261130-021711`（ECR 仓库 `evp/mesh`，`scanOnPush`，v2 清单）。CUDA 12.8.1 + cuDNN devel、**Ubuntu 24.04、Python 3.12**（系统自带的 python3，装进 `/opt/venv`，所以不受 PEP 668 限制）、torch 2.7.1+cu128、pillow 13.0.0、numpy 2.3.5、rembg 2.0.88（scipy 1.16.3、scikit-image 0.26.0、tifffile 2026.11.16、xatlas 0.0.11）、**transformers 5.10.4、diffusers 0.38.0、accelerate 1.15.0**。之前的版本：`20261125-082201`（transformers 4.48.3 / diffusers 0.31.0 / accelerate 1.3.0）、`20261125-072302`（numpy 1.26.4 / rembg 2.0.60 / xatlas 0.0.9）、`20261125-061845`（Ubuntu 22.04 / Python 3.10 / pillow 12.3.0），对比见第 5 节末尾。固定的版本见 `requirements.txt`，其中：

- `transformers==5.10.4`、`diffusers==0.38.0`、`accelerate==1.15.0`、`huggingface-hub==1.5.0`、`tokenizers==0.22.2`、`safetensors==0.8.0`（见第 5 节「transformers 5 / diffusers 0.38」）。Dockerfile 给 Hunyuan3D 打一处补丁：Paint 的多视角管线加 `trust_remote_code=True`。
- `xatlas`、`rembg`、`onnxruntime`、`omegaconf`、`pygltflib`、`pymeshlab`、`trimesh`。
- Paint 的两个扩展在镜像里编译：`custom_rasterizer`（CUDA，`TORCH_CUDA_ARCH_LIST="8.9;12.0"`，覆盖 L40S 和 Blackwell RTX PRO）和 `mesh_processor`（C++，`build_ext --inplace`，不然渲染器会退回到慢的纯 Python 版本，导入检查会拦下这种情况）。
- `HF_HUB_DISABLE_SYMLINKS=1`。

依赖能否解析已在本机用 `pip install --dry-run --platform manylinux_x86_64 --python-version 3.10` 检查过（78 个包，torch 来自 cu128 索引）。改过的版本：`pygltflib` 1.16.3 只有源码包，改成 1.16.5。

适配层：

- 启动时先跑导入检查（失败就退出，worker 随即关机），然后在后台加载 `MESH_PRELOAD`（默认就是默认模型）和 rembg，加载完 `/ping` 才返回 200。另一个形状模型和 Paint 在第一次用到时加载，之后常驻（三个加起来在 32 GB 卡上也放得下）。
- 处理：解码图片 → 不是真正的抠图（至少 1% 像素 alpha ≤ 16）时用 rembg 去背景 → 形状模型（`octree_resolution`、`steps`、`guidance`、`seed`）→ `FloaterRemover`、`DegenerateFaceRemover`、`FaceReducer` 减到 `max_faces` → 可选 Paint → 导出 GLB。
- 贴图时先减到最多 4 万面再上色：Paint 的 UV 展开（xatlas）和烘焙在 CPU 上跑，在很密的网格上会卡住（在另一个项目实测过 100 万面卡了 9 小时以上），Hunyuan 官方也是先减到约 4 万面。
- 响应：`{"glb_b64", "seconds", "meta": {"model", "render_s", "faces", "vertices", "raw_faces", "textured", "peak_vram_gb", "torch_peak_gb", "gpu", "shape_s", "post_s", "paint_s", "rembg_s", "load_s", "host_peak_rss_gb", "host_avail_gb", ...}}`。`peak_vram_gb` 用 nvml 采样（含 CUDA 上下文和缓存），`torch_peak_gb` 是 torch 自己的峰值；`host_peak_rss_gb` 是适配层进程的内存峰值，`host_avail_gb` 是整机剩余内存（`MemAvailable`）。
- 每次加载模型前后调用 `malloc_trim(0)`（`serve.trim()`），把已释放的内存还给系统，原因见第 5 节「transformers 5 / diffusers 0.38」。

## 5. 实测（2026-11-25，us-east-1）

镜像 `evp/mesh:20261125-061845`（Python 3.10，10.6 GB 压缩，构建约 9 分钟；3.12 镜像的重跑见本节末尾）。输入是图像模块按第 1 节的模板出的「一只坐着的猫」概念图（1440×1440，seed 42），每个用例 seed 42、30 步、`octree_resolution` 256、`guidance` 5.0。两轮都从 0 实例开始，按 2mini → 2.0 → 贴图的顺序在同一台工作机上连着跑，所以第一个用例含冷启动，后面的用例含第一次加载那个模型的时间。

<img src="media/previs/mesh_cat_concept.jpg" width="200"> <img src="media/previs/mesh_cat_variants.jpg" width="640">

左：概念图。右三张（本机 `infra/mesh/preview/render.sh`，相机在 +Z）：2mini 白模、2.0 白模、2mini + Paint 贴图。

| 用例 | 机型 | 从提交到拿到 GLB | 工作机用时（`render_s`） | 其中 | 面数（原始 → 减面后） | 峰值显存（nvml / torch） |
|---|---|---|---|---|---|---|
| 2mini，只出几何（冷启动） | 按需 g7.2xlarge（RTX PRO 4500 Blackwell 32 GB） | **357 秒**、359 秒 | 13.8 秒、12.9 秒 | 形状 8.7 秒，清理减面 4–5 秒，去背景 0.2 秒 | 455,270 → 60,000 | 5.6 / 4.3 GB |
| 2.0，只出几何 | 同一台 | 41 秒、51 秒 | 36.3 秒、33.9 秒 | 第一次加载 16 秒，形状 14 秒，减面 3–6 秒 | 513,854 → 60,000 | 10.5 / 9.1 GB（2mini 也常驻） |
| 2mini + 贴图 | 同一台 | 41 秒、41 秒 | 37.5 秒、37.2 秒 | 第一次加载 Paint 13 秒，Paint 12 秒，形状 7 秒 | 455,270 → 40,000 | 22.1 / 18.3 GB（三个模型都常驻） |
| 2.0 + 贴图 | 同一台 | 41 秒 | 33.4 秒 | 形状 14 秒，Paint 12 秒 | 513,854 → 40,000 | 22.1 / 18.3 GB |

两个数字的格子是两轮（第二轮在前）。第一轮的输入没有去背景（见下面的问题 1），面数和形状都不能用，只取了时间。

冷启动 357 秒的分解（第二轮）：提交后依次尝试容量选项 24 秒拿到实例，开机到 bootstrap 开始 52 秒，bootstrap 开始到 `/ping` 200 共 257 秒，其中拉镜像 136 秒、同时拷权重 49 秒（23 GB），容器启动、导入检查、加载 2mini 和 rembg 约 70 秒；之后第一个任务 14 秒，加上轮询间隔。

GLB 大小：白模约 1.1 MB；带贴图 4.4–4.9 MB（2048² 底色贴图）。

**选型：默认 2mini。** 白模预演只用轮廓和比例，2mini 的轮廓和 2.0 一样完整，表面反而更干净：2.0 把概念图里的毛发纹理做成了一道道凸起（上图中间），2mini 平滑得多。2mini 快 2.6 倍（13.8 秒对 36 秒，热状态下 2.0 约 20 秒），显存少一半。要更多表面细节时可以在请求里选 `hunyuan3d-2`。

**机型：** 两轮都拿到按需 g7.2xlarge（us-east-1a）。三个模型全部常驻时峰值 22.1 GB，32 GB 的卡还有余量，所以最便宜的 Spot g7.2xlarge（约 $0.51/小时）也能跑。容量顺序（`mesh.json`）：按需 g7.2xlarge → g6e.2xlarge → g7e.2xlarge，然后同样顺序的 Spot，每种两个可用区。g7.2xlarge 排第一是因为它是唯一实测跑通的机型；g6e（L40S，sm_89）和 g7e（RTX PRO 6000，sm_120）用的是同一个镜像，扩展编译时包含这两种架构，显存更大，但没有在上面实际跑过。g6e 按需更便宜（$2.24 对 $2.52/小时），但第二轮时它排第一，控制器仍然用了 24 秒才落到 g7.2xlarge（尝试记录没有保存，推测 g6e 当时没有容量）。

### 端到端（工作室接口）

在自己起的工作室（127.0.0.1:8769，单独的 `EVP_DATA`）上 `POST /api/assets/model/image3d`，`{"prompt": "一只坐着的猫", "target": {"axis": "h", "metres": 0.3}}`：

- 第二轮：486 秒完成。概念图 433 秒（图像模块从 0 冷启动），网格 30 秒（工作机已热），规范化 + 转台图 20 秒。入库 `model`，`meta.size` = **[0.302, 0.300, 0.261] 米**（高 0.3 米，误差 < 0.001%），60,000 面，`source` 带 `prompt` / `model` / `seed` / `target`。
- 第一轮：358 秒（概念图 51 秒，网格工作机冷启动中等了 283 秒）。

放进布景（`infra/mesh/set_still.py`：B 的镜头编译和检查 0 个问题，Remotion + swangle 渲染第 45 帧），旁边是四冲程示例发动机，尺寸标注 0.30 m：

<img src="media/previs/mesh_cat_in_set.jpg" width="640">

### 朝向

- **+Y 向上**：网格直立，`normalize-glb` 落地后底面在 y = 0（`bbox.min[1]` = 0）。
- **输入图的视角 = +Z**：从 +Z 看（上面三张预览的相机）和概念图的画面一致。Hunyuan 把输入图当作正视图，和 glTF「正面朝 +Z」的约定一致，所以 normalize 和适配层都不用转。
- 概念图模板要的是「三分之二侧视角」，所以物体本身的正面并不正对 +Z：这只猫的脸朝向 −X 偏 +Z 约 45°。需要它正面朝镜头时，在布景里给物体加 `rot_deg: [0, 45, 0]` 一类的转角（`SetObject.rot_deg`），不要在资产里改。

### 修过的问题

1. **白色地面被重建成一块底板。** 图像模块输出的 PNG 是 RGBA，透明度最低 181（几乎不透明），适配层把「有透明度小于 255 的像素」当成已经抠好的图，跳过了 rembg（第一轮 `rembg_s` 都是 0），结果概念图里的白色地面变成了猫脚下一块破碎的底板（`raw_faces` 也少了 9 万）。改成：至少 1% 的像素几乎全透明（alpha ≤ 16）才算抠图；工作室端 `mesh.prepare_image()` 同样规则，不算抠图的 RGBA 先铺到白底上转成 RGB。镜像重建为 `20261125-061845`，第二轮 `rembg_s` 0.1–0.2 秒，底板消失。
2. **第一次构建失败**：`custom_rasterizer` 用 `--no-build-isolation` 构建，venv 里没有 `wheel`（`invalid command 'bdist_wheel'`）。Dockerfile 先装 `setuptools==75.8.0`、`wheel==0.45.1`。

### Python 3.10 → 3.12（2026-11-25）

镜像换成 Ubuntu 24.04 / Python 3.12 / pillow 13.0.0（`evp/mesh:20261125-072302`）后，用同一张概念图、seed 42，从 0 实例重跑了三个用例（按需 g7.2xlarge，us-east-1a）。`requirements.txt` 里除 pillow 以外的固定版本都有 cp312 的 x86_64 wheel（`pip install --dry-run --platform manylinux… --python-version 3.12 --only-binary=:all:` 解析出 79 个包），所以都没改；只有 omegaconf 依赖的 antlr4-python3-runtime 4.9.3 仍是源码包，和 3.10 时一样在构建时编译。构建时的导入检查全部通过，包括 hy3dgen.shapegen / texgen 和两个 Paint 扩展（`mesh_processor.cpython-312-x86_64-linux-gnu.so`）。

| 用例 | 工作机用时 3.10 → 3.12 | 原始面数 3.10 → 3.12 | 减面后 | 峰值显存 3.10 → 3.12 | 包围盒尺寸差 |
|---|---|---|---|---|---|
| 2mini（冷启动：提交到拿到 GLB 357 → 335 秒） | 13.8 → 13.8 秒 | 455,270 → 455,270 | 60,000 | 5.6 → 5.6 GB | 0.00% |
| 2.0 | 36.3 → 36.2 秒 | 513,854 → 513,854 | 60,000 | 10.5 → 10.5 GB | 0.00% |
| 2mini + 贴图 | 37.5 → 36.0 秒 | 455,270 → 455,270 | 40,000 | 22.1 → 22.2 GB | 0.00% |

几何没有变化：面数一样，包围盒逐位相同（`infra/mesh/compare.py` 从 GLB 的 POSITION min/max 读出），文件的哈希不同。2.0 白模在 3.10 和 3.12 下的渲染图 PSNR 是 79 dB（肉眼看不出差别）。去背景这条路也重新跑过（输入的 RGBA 不算抠图，铺白底后在工作机上跑 rembg，`rembg_s` 0.1–0.2 秒），没有底板。冷启动：拉镜像 138 秒，拷权重 48 秒，开机到 `/ping` 256 秒，和 3.10 一样。

<img src="media/previs/mesh_py310_vs_py312.jpg" width="900">

左：Python 3.10 镜像；右：Python 3.12 镜像，2mini + Paint 贴图，相机在 +Z 和 +X。

### numpy 2 / rembg 2.0.88（2026-11-25）

镜像 `20261125-082201`：numpy 1.26.4 → 2.3.5，rembg 2.0.60 → 2.0.88（修复 Dependabot 告警 #96、#97、#144），scipy 1.16.3、scikit-image 0.26.0、tifffile 2026.11.16 是 rembg 2.0.88 要求的版本。xatlas 0.0.9 → 0.0.11：0.0.9 的 wheel 是用旧版 pybind11（2.12 之前）编的，只认 numpy 1 的数组结构；0.0.11（2025-07）支持 numpy 2，它负责 Paint 的 UV 展开。Paint 的两个扩展在镜像里用 numpy 2 重新编译。

同一张概念图、seed 42、从 0 实例，按需 g7.2xlarge（`compare.py`，和 `20261125-072302` 比）：

| 用例 | 工作机用时 | 原始面数 | 峰值显存 | 包围盒最大偏差 |
|---|---|---|---|---|
| 2mini | 13.8 → 14.3 秒 | 455,270 → 484,828（+6.5%） | 5.6 → 5.6 GB | 3.86% |
| 2.0 | 36.2 → 36.4 秒 | 513,854 → 512,572（−0.2%） | 10.5 → 10.5 GB | 1.64% |
| 2mini + 贴图 | 36.0 → 37.9 秒 | 455,270 → 484,828（+6.5%） | 22.2 → 22.2 GB | 3.90% |

差别全部来自 rembg 的抠图，numpy 2 本身不改变结果：

- **同一张抠图对照**：把 rembg 2.0.60 / numpy 1.26.4 在 CPU 上生成的抠图（RGBA，md5 `9ae30e46…`，工作机原样收到）直接喂给新旧两个镜像（跳过 rembg）。旧镜像 `072302`（numpy 1）：2mini 451,942 面、2.0 515,214 面；新镜像 `082201`（numpy 2）：**完全相同**，包围盒逐位相同（偏差 0.0%）。
- **抠图本身**：同一张 1024 px 输入、同一个 u2net 模型，rembg 2.0.88 的蒙版比 2.0.60 前景多 1.4%（294,970 → 299,067 像素），边缘更软更宽，形状一样。形状模型对输入很敏感（同一张图只是转一次 JPEG，原始面数就差 13%），所以面数和包围盒跟着变。
- 去背景三种输入都正常：不透明 RGBA（铺白底后跑 rembg）、白底 RGB、已经抠好的 RGBA（跳过 rembg）；`rembg_s` 0.1–0.2 秒，没有运行时下载。

验收标准是**视觉上等价**：

<img src="media/previs/mesh_rembg2088_numpy2.jpg" width="900">

上：`072302`（numpy 1.26 / rembg 2.0.60 / xatlas 0.0.9）；下：`082201`（numpy 2.3.5 / rembg 2.0.88 u2net / xatlas 0.0.11），2mini + Paint 贴图，相机在 +Z 和 +X。两只都是完整的猫，贴图干净，没有 UV 断裂；新版头更圆、耳朵小一点，侧面身体更饱满，属于不同抠图带来的正常差别。

### transformers 5 / diffusers 0.38（2026-11-30）

镜像 `20261130-021711`，修复 Dependabot 告警 #85–#103（17 条，都在 `infra/mesh/container/requirements.txt`）：

| 包 | 旧 → 新 | 告警 | 说明 |
|---|---|---|---|
| transformers | 4.48.3 → **5.10.4** | #85–#95、#100–#102（最高要求 ≥ 5.10.0） | 5.10.0 在 PyPI 上已撤回（yanked），取同一版本线最新的补丁版 |
| diffusers | 0.31.0 → **0.38.0** | #98、#99 | |
| accelerate | 1.3.0 → **1.15.0** | #103（受影响范围 ≤ 1.14.0，没有标注修复版） | 1.15.0 是范围外最低的版本 |
| huggingface-hub | 0.28.1 → 1.5.0 | | transformers 5.10 要求 ≥ 1.5.0、< 2 |
| tokenizers | 0.21.0 → 0.22.2 | | transformers 5.10 要求 ≥ 0.22.0、≤ 0.23.0（0.23.0 没有发布） |
| safetensors | 0.5.3 → 0.8.0 | | diffusers 0.38 要求 ≥ 0.8.0 |

都取能清掉告警且彼此兼容的最低版本。依赖解析：`uv pip compile --python-version 3.12 --python-platform x86_64-manylinux_2_39`（torch 来自 cu128 索引）解析出 105 个包，没有冲突、没有撤回版本。

**补丁（Dockerfile，幂等）**：diffusers 0.38 加载本地自定义代码时要求 `trust_remote_code=True`，否则报 `contains custom code in pipeline.py which must be executed`。Paint 的多视角模型正是这样加载的：`hy3dgen/texgen/utils/multiview_utils.py` 用 `custom_pipeline=<hunyuanpaint 目录>`，权重里的 unet 也是自定义组件（`unet/modules.py`）。两份代码都是固定版本（`HY_SHA` 和 `mesh.json` 里权重的 sha），所以只在这一个调用上加 `trust_remote_code=True`。构建时检查补丁已生效，并且 hy3dgen 里没有别的 `custom_pipeline=` 调用。transformers 5 不需要补丁：hy3dgen 用的 CLIP / Dinov2 类、diffusers 的 `Attention`、`BasicTransformerBlock`、`FeedForward`、`is_accelerate_version` 和 accelerate 的 `cpu_offload_with_hook` 都还在。

**导入检查**（`check_imports.py`）现在还覆盖 shapegen 的 pipelines / conditioner / moe_layers、texgen 的 pipelines / multiview_utils / dehighlight_utils / hunyuanpaint 管线和 unet，并且像 Paint 那样通过 diffusers 解析一次自定义管线类（`HunyuanPaintPipeline`），所以这类破坏会在构建时失败，而不是到第一个 GPU 请求才发现。

**本机 CPU 对照**（aarch64，py3.12 venv，torch 2.7.1 CPU，新旧两套固定版本各一个 venv，同一张抠图）：2mini 的图像编码（Dinov2）输出逐位相同，5 步 / `octree_resolution` 96 生成的网格 GLB 的 md5 相同；Paint 的多视角管线和去光照管线在新版本下都能加载，组件类型、unet 参数量（18.3 亿）和权重哈希、CLIP 文本编码输出都和旧版本相同。

**GPU 实测**：同一张概念图（`jobs/image-ec2/out/20261125T062828-f645b284.0.png`）、seed 42、从 0 实例，按需 g7.2xlarge（us-east-1a），`compare.py` 和 `082201` 比（2.0 + 贴图在 `082201` 时没有跑，所以表里没有）：

| 用例 | 工作机用时 | 原始面数 | 减面后 | 峰值显存 | 包围盒最大偏差 |
|---|---|---|---|---|---|
| 2mini（冷启动：提交到拿到 GLB 335 秒） | 14.3 → 14.2 秒 | 484,828 → 484,828 | 60,000 | 5.6 → 5.6 GB | 0.00% |
| 2.0 | 36.4 → 36.1 秒 | 512,572 → 512,572 | 60,000 | 10.5 → 10.5 GB | 0.00% |
| 2mini + 贴图 | 37.9 → 39.0 秒 | 484,828 → 484,828 | 40,000 | 22.2 → 22.1 GB | 0.00% |
| 2.0 + 贴图 | 32.4 秒 | 512,572 | 40,000 | 22.2 GB | （同一镜像两轮之间 0.00%） |

几何没有变化：面数一样，包围盒逐位相同。贴图（2048² 底色）和 `082201` 比 PSNR 44.8 dB，0.16% 的像素差超过 16 级；同一新镜像两轮之间是 67–77 dB。肉眼看不出差别：

<img src="media/previs/mesh_transformers5.jpg" width="640">

上：`082201`（transformers 4.48.3 / diffusers 0.31.0）；下：`20261130-021711`（transformers 5.10.4 / diffusers 0.38.0），2mini + Paint 贴图，相机在 +Z 和 +X。

**内存问题和修复**：第一次 GPU 测试（镜像 `20261130-011800`）里，2mini → 2.0 之后第一次加载 Paint 时容器直接退出（日志在加载权重中途断掉，没有 Python 报错），第二台工作机上同样的顺序又成功了，所以是偶发问题。当时 worker 没有记录容器的退出原因，加上记录后，下一轮的数据显示整机内存很紧：g7.2xlarge 只有 32 GB 内存，加载完 2.0 后 `MemAvailable` 只剩 13.1 GB（进程峰值 22.2 GB），而 Paint 加载要先把约 7 GB 的 fp32 `.bin` 权重读进内存。原因是形状模型先在 CPU 上以 fp32 构建再搬到 GPU，释放的内存被 glibc 留在进程里。本机 CPU 实测：加载 2mini 后删除并 `gc`，新版本 RSS 还剩 5.7 GB（旧版本 3.5 GB），调 `malloc_trim(0)` 后回到 0.4 GB。适配层现在在每次加载模型前后调用 `malloc_trim(0)`，之后同样的顺序：

| 加载完 | `MemAvailable` 修复前 → 后 | 进程峰值 修复前 → 后 |
|---|---|---|
| 2mini | 20.6 → 25.6 GB | 12.3 → 12.3 GB |
| 2.0 | 13.1 → 25.6 GB | 22.2 → 17.1 GB |
| Paint（三个模型都常驻） | 10.7 → 24.3 GB | 22.2 → 17.1 GB |

第一次崩溃时没有留下 OOM 记录（加上记录前就关机了），所以不能确定就是内存不足，不过以上数据和崩溃的位置一致，修复后余量增加约 13 GB。worker（`infra/gpu_ec2/worker/worker.py`）现在会把容器的退出码、`OOMKilled`、内核里的 OOM 记录和 `free -m` 一起写进 S3 上的日志，以后再出现时能查到原因。修复后的完整一轮（四个用例）和下面的端到端检查都在同一台工作机上通过。

**端到端（工作室接口）**：在 127.0.0.1:8769（单独的 `EVP_DATA`）上 `POST /api/assets/model/image3d`，`{"prompt": "一只坐着的猫", "target": {"axis": "h", "metres": 0.3}}`，474 秒完成（概念图：图像模块从 0 冷启动约 7 分钟；网格 20 秒，工作机已热；规范化 + 转台图 25 秒）。入库 `model`，`size` = **[0.310, 0.300, 0.258] 米**（高 0.3 米），60,000 面，原始面数 484,828（和 bench 的 2mini 相同，说明概念图也逐位相同），`source` 带 `prompt` / `model` / `seed` / `target`。

本次用量：mesh 工作机 g7.2xlarge 按需四台，共约 0.52 小时（01:34–01:41 崩溃那一轮、01:46–01:54 诊断、02:06–02:15 加诊断信息的完整一轮、02:26–02:35 修复后的完整一轮 + 端到端），约 $1.31；图像模块 g6e.2xlarge 按需一台约 0.14 小时（端到端用完即停），约 $0.31；构建机 c7i.4xlarge 三次共约 0.52 小时，约 $0.37。合计约 $2.0。所有实例都已终止。

### 复现

```bash
python3 infra/mesh/builder.py launch            # 约 9-10 分钟；记下输出里的 image
python3 infra/mesh/builder.py status <run>      # status.json：build=0
# 把 infra/gpu_ec2/modules/mesh.json 的 "image" 改成上面的 tag
python3 infra/mesh/bench.py --cases 2mini,2,2mini+tex,2+tex --stop   # 从 0 实例；先用图像模块出概念图
infra/mesh/preview/render.sh data/mesh_smoke/2mini.glb out.jpg clay 0 90
EVP_DATA=<工作室数据目录> python3 infra/mesh/set_still.py <data/assets/<id>> set.png --engine
```

本次 GPU 用时：mesh 工作机两台 g7.2xlarge 按需，06:10–06:17 和 06:28–06:37，共 0.26 小时（第一台由 `bench.py --stop` 终止，第二台用 `GpuEC2("mesh").stop()`）；概念图用的图像模块 g6e.2xlarge 按需两台，各自出图后闲置 15 分钟自己关机，共约 0.8 小时；构建机 c7i.4xlarge 三次共约 0.4 小时（非 GPU，构建完自己关机）。

## 6. 工作室接口

`POST /api/assets/model/image3d`，JSON：

```json
{"prompt": "一只坐着的猫", "target": {"axis": "h", "metres": 0.3},
 "model": "", "texture": false, "seed": 42, "name": "猫", "project_id": null}
```

- `prompt` 和 `image_asset`（素材库里的图片 id）只能给一个；`target.axis` 是 `w / h / d / longest`，`metres` 在 0.001–1000 之间。
- 返回 202 `{"task_id", "status": "queued", ...}`。任务状态 `GET /api/mesh/tasks/{id}`（`queued|running|done|failed`、`step`、`notes`、完成后的 `asset_id` 和 `mesh_meta`），文件 `GET /api/mesh/tasks/{id}/concept|input|raw`，失败重试 `POST /api/mesh/tasks/{id}/retry`（已有的概念图和原始 GLB 直接复用），列表 `GET /api/mesh/tasks`，GPU 状态 `GET /api/mesh/status`。
- 输入图片在工作室端检查并重新编码成 PNG（png / jpg / webp，短边 ≥ 128，长边 ≤ 8192，≤ 20 MB，长边缩到 1024，保留透明通道：带透明通道的图在工作机上跳过去背景）。
- 规范化通过 `mesh_api.set_normalize(fn)` 注入，默认调 A 的 `app.previs.assets_build.normalize(raw_glb, target, source, name, project_id)`。`source` 写 `{"type": "image3d", "model", "seed", "target", "prompt" 或 "image_asset"}`（对应 `types.ts` 的 `ModelMeta.source`）。

## 7. IAM（用户已于 2026-11-25 用管理员身份跑过）

本模块加了两条内联策略，不改已有的策略：`evp-gpu-worker` 的 `evp-gpu-worker-mesh`（MeshJobs、MeshJobsList、MeshEcrPull），`evp-video-builder` 的 `evp-builder-mesh`（MeshBuildRun、MeshEcrPush），集成方已实际核对。重建时在 CloudShell 的仓库根目录跑：

```bash
aws iam put-role-policy --role-name evp-gpu-worker --policy-name evp-gpu-worker-mesh \
  --policy-document file://infra/mesh/iam/worker-mesh.json
aws iam put-role-policy --role-name evp-video-builder --policy-name evp-builder-mesh \
  --policy-document file://infra/mesh/iam/builder-mesh.json
aws iam get-role-policy --role-name evp-gpu-worker --policy-name evp-gpu-worker-mesh --query PolicyName --output text
aws iam get-role-policy --role-name evp-video-builder --policy-name evp-builder-mesh --query PolicyName --output text
```

`infra/gpu_ec2/grant_worker_role.sh` 也加上了 mesh 的几行（工作机的 `jobs/mesh-ec2/*`、`evp/mesh` 拉取，构建机的 `evp-builder-mesh`），以后整套重建时一起生效。权重读取（`weights/*`）、ECR 登录和 PassRole 已有，不用再加。

## 8. 成本

- 权重 23 GB S3 标准存储约 $0.54/月；镜像约 10 GB 约 $1/月。
- 一次使用：冷启动 6 分钟 + 几次生成（每次 15–40 秒）+ 闲置 15 分钟，约 22 分钟。按需 g7.2xlarge（$2.52/小时）约 $0.9，Spot g7.2xlarge（约 $0.51/小时）约 $0.2。提示词入口另外要启动图像模块（按需 g6e.2xlarge 约 22 分钟，约 $0.8）。
- 构建一次镜像：c7i.4xlarge（$0.71/小时）约 10 分钟，约 $0.12。
