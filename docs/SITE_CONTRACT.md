# Cinematic 3D Website generator（接口约定）

Branch `feat/site-generator`（从 master 3d6877f 开）。本文件先定各部分之间的接口，再并行实现，最后集成验收。
每个部分只改 §10 里属于自己的文件。界面文字用中文，代码注释用英文。

## 1. 目标和范围

一句话主题 + 若干 3D 模型 → 一个滚动叙事的电影感 3D 静态网站：每一节一个镜头和一段文案，滚动时相机在模型之间运动，
部件有标注，参数表带出处。第一版只做一种网站：**装备 / 产品展示页**，4–8 节。验收样例：中国 2000 年之后的主战陆军装备，
先做 ZTZ-99A 一节完整页面，再加 ZTQ-15、ZTL-11、直-10。

不在第一版：自由形态的网站、多页面、用户登录、在线编辑器。

交付物：`data/sites/<id>/dist/`（纯静态文件，`index.html` + `assets/`，不需要构建步骤就能打开），工作室里在
`/sites/<id>/` 预览；可选一键部署到 S3 + CloudFront（人工点按钮，见 §9）；可选录一段滚动 MP4（给讲解视频用）。

## 2. 流程

```
需求（主题、brief、风格、模型列表）
 → research（复用 app.canvas.research：AgentCore Web Search，事实带出处）
 → plan（Opus：SitePlan，§4）
 → assets（导入 / 校验 / 缩放到真实尺寸 / 减面压缩，§3）          ┐ plan 和 assets 并行，plan 只需要模型的尺寸和部件列表
 → design（Opus：theme.json + 一节样板 section，截图自查 ≤2 轮）  ┘
 → [sample_review]（可选人工确认）
 → sections（多个 sub-agent 并行，每个 1–2 节：写 → 检查 → 滚动截图 → 自查 → 改）
 → review（各节截图 + 性能预算，一次视觉调用，问题交回原 sub-agent 改 1 轮）
 → package（dist/，资产 hash 命名，许可证页）
 → evaluate（§8，eval/report.json）
 → [record]（可选：滚动录屏 MP4）  → [deploy]（可选，人工）
```
Opus 调用一律经 `app.llm`（`ask` / `ask_images` / `converse_tools`）。测试里全部 mock。

## 3. 资产（part A，`server/app/site/assets.py`）

### 3.1 来源
- **素材库 GLB**：`app.assets` 现有的素材（只读调用它的函数或 HTTP 接口，不改它的文件）。
- **Sketchfab**：`import_sketchfab(uid, token) -> Asset`。用 Sketchfab Download API（需要用户的 API token，
  从设置或环境变量 `SKETCHFAB_TOKEN` 读，绝不写进日志和仓库）。导入前读 `/v3/models/<uid>` 的 license：
  只接受 `CC Attribution`、`CC0`、`CC Attribution-ShareAlike`；`Free Standard` / `Standard` 标记为
  `deploy_ok: false`（可以本地预览，部署时被拦，见 §9）；`NonCommercial` / `NoDerivs` 拒绝（会被减面压缩 = 改作）。
- **上传 GLB**：同素材库。
- **图生 3D**：只用于配角和道具（`app.mesh`），不作主角。

### 3.2 资产记录 `data/sites/_assets/<asset_id>/asset.json`
```json
{"id": "ztz99a-42manako", "name": "ZTZ-99A", "source": "sketchfab", "uid": "4599114a...", "author": "42manako",
 "author_url": "https://sketchfab.com/42manako", "url": "https://sketchfab.com/3d-models/...-4599114a...",
 "license": "CC Attribution", "license_url": "https://creativecommons.org/licenses/by/4.0/",
 "deploy_ok": true, "attribution": "ZTZ-99A by 42manako, CC BY 4.0, modified (decimated, compressed)",
 "real_length_m": 11.0, "up": "y", "forward": "+z",
 "raw": {"file": "raw.glb", "bytes": 0, "triangles": 245912},
 "web": {"file": "web.glb", "bytes": 0, "triangles": 0, "textures": "ktx2|webp", "draco": false, "meshopt": true},
 "bbox_m": [[-1.7, 0, -5.5], [1.7, 2.4, 5.5]],
 "parts": [{"name": "turret", "node": "Turret_01", "center_m": [0, 2.0, 0.5]}],
 "thumb": "thumb.jpg", "turntable": "turntable.mp4"}
```
- `raw.glb` 和 `web.glb` 都**不提交到 git**（`data/` 已在 gitignore）。仓库里只提交小的测试夹具（自己生成的简单 GLB）。
- 尺寸：按 `real_length_m`（来自 research 的事实，或用户填写）等比缩放；`up` / `forward` 归一化后底面落在 y=0。
- 减面压缩：`web.glb` 的三角形预算默认 15 万（主角）/ 3 万（配角），meshopt 压缩，贴图最长边 2048、转 WebP（KTX2 有现成
  编码器时用 KTX2）。工具用 `@gltf-transform/*` + meshoptimizer（`infra/previs` 已有 core/extensions；需要新增包时写进
  `infra/site/packages.txt` 和 `infra/site/setup.sh`，钉版本）。
- `parts`：从节点名和包围盒自动提取前 30 个有名字的节点（名字、中心点、包围盒），给 plan 用来放标注。

```python
def import_sketchfab(uid: str, token: str, real_length_m: float | None = None, log=None) -> dict
def import_glb(path: Path, meta: dict, log=None) -> dict          # 素材库 / 上传
def optimize(asset_id: str, budget_tris: int, log=None) -> dict    # 生成 web.glb，更新 asset.json
def load_asset(asset_id: str) -> dict
def check_license(meta: dict) -> tuple[bool, bool, str]            # (允许导入, 允许部署, 原因)
```

## 4. 网站规划（part B，`server/app/site/plan.py`）

```python
def write_plan(topic: str, brief: str, assets: list[dict], facts: dict, *, sections: int = 6,
               language: str = "中文", log=None) -> dict      # SitePlan
def validate_plan(plan: dict, assets: list[dict]) -> list[str]   # 问题列表，空 = 通过
```
`SitePlan`（`data/sites/<id>/plan.json`）：
```json
{"title": "...", "subtitle": "...", "language": "zh",
 "sections": [
  {"id": "hero", "kind": "hero|showcase|parts|specs|compare|timeline|outro",
   "heading": "...", "body": "≤120 字", "facts": ["f1"],
   "assets": ["ztz99a-42manako"],
   "camera": {"keys": [{"p": 0.0, "pos": [8, 2.2, 9], "target": [0, 1.2, 0], "fov": 35},
                       {"p": 1.0, "pos": [-6, 1.6, 7], "target": [0, 1.4, 0], "fov": 30}],
              "ease": "easeInOutCubic"},
   "hotspots": [{"part": "turret", "label": "炮塔", "text": "≤40 字", "at": 0.4}],
   "specs": [{"k": "全重", "v": "约 54 吨", "fact": "f3"}],
   "mood": "dusk|studio|desert|night|snow"}]}
```
- 坐标单位是米，原点是主角底面中心；`p` 是本节的滚动进度 0..1。
- 数字必须来自 facts（带 fact id）或标「约」；没有出处的数字不写（和 Canvas 的分镜规则一致）。
- `validate_plan`：节数、kind 枚举、相机不进入模型包围盒（加 0.3 m 余量）、target 在场景内、hotspot 的 part 存在、
  fact id 存在、文案长度。

## 5. 运行时和场景 kit（part C，`server/app/site/runtime/`）

一个**不需要构建**的前端运行时：ES modules + importmap，three 0.178.0（和 3D 预演同版本）及其 examples
（GLTFLoader、MeshoptDecoder、KTX2Loader、RoomEnvironment、EffectComposer、UnrealBloomPass、BokehPass、CSS2DRenderer）
**vendored** 到 `runtime/vendor/`（从 npm 包复制，写明版本和 MIT 许可证）。不依赖 CDN。

```
runtime/
  index.html          模板：__TITLE__、__THEME__、__PLAN__、__SECTIONS__ 占位符
  site.js             入口：加载资产、建场景、滚动控制、逐节调用 section 模块
  kit.js              场景 kit（§5.1），所有 section 共用
  vendor/three/...    vendored three 0.178.0
```
滚动：自己实现（不 vendor GSAP，避免许可证问题）：每节占 `100vh × section.length`（默认 1.6），`p` = 本节滚动进度；
`window.__seek(globalP)` 直接设置滚动进度并同步渲染一帧，供截图和录屏用（不依赖 rAF 节奏）。

### 5.1 kit API（`kit.js` 导出 `makeKit(ctx)`，返回对象）
`camPath(keys, p, ease)`、`lookAt`, `ease(name, t)`, `reveal(p, at, dur)`, `lightRig(mood)`, `envMap(mood)`,
`ground(kind)`, `fog(mood)`, `bloom(strength)`, `dof(focusDist, aperture)`, `hotspot(part, label, text)` → 返回句柄
`.show(alpha)`, `partWorldPos(asset, part)`, `highlight(asset, part, alpha)`, `explode(asset, parts, t)`（部件沿法向分离）,
`textIn(el, p, at)`, `specTable(el, rows, p)`, `rand(seed)`。都只依赖参数和 `p`（同一个 p 渲染结果相同）。

### 5.2 section 模块（由 sub-agent 写）
```js
export default {
  id: "hero",
  setup(ctx) {},            // 建本节需要的对象（只建一次）
  update(ctx, p) {},        // 每次滚动：只依赖 p；相机、灯光、标注、文字
  teardown(ctx) {}          // 离开本节时隐藏本节对象
}
```
`ctx = {THREE, scene, camera, renderer, kit, theme, plan, section, assets: {id: {root, meta}}, dom: {heading, body, aside}}`。
禁止：`fetch` / 网络（资产由 site.js 预先加载）、`Math.random`、`Date`、`setTimeout`/`setInterval`、`requestAnimationFrame`、
直接改 `renderer` 设置、加载新模型。静态检查函数 `check_section(src) -> [problems]`（node --check + 禁用 API）。

### 5.3 截图（part C 提供，Python）
```python
def render_stills(site_dir: Path, shots: list[tuple[str, float]], out_dir: Path, w=1600, h=900) -> tuple[list[Path], list[dict]]
    # shots = [(section_id, p)]；用 Playwright Chromium + --use-angle=swiftshader --enable-unsafe-swiftshader（这台机器没有 GPU，
    # 和 3D 预演一样用软件 WebGL）；返回图片和 console / 页面错误。每张图同时返回 renderer.info（三角形、draw call）。
def build_page(site_dir: Path, plan: dict, theme: dict, sections: dict[str, str], assets: list[dict]) -> Path
    # 生成 dist/index.html + 拷贝 runtime + web.glb；sections={id: 源码}，缺的节用内置的标题节兜底。
```

## 6. 样张与设计约定（part D，`server/app/site/design.py`）
```python
def make_design(sd: "SiteContext", log=None, feedback=None, preset: dict | None = None) -> dict
    # 写 theme.json + 样板节 sections/<id>.js；样板选 kind=showcase 的第一节。截图 5 个 p 值 + 一次视觉检查，≤2 轮，
    # 第一轮没有 error 就结束。feedback = 人工意见，优先级最高。
```
`theme.json`：`{palette: {bg, ink, dim, accent, accent2}, font: {head, body}, type: {h1, h2, body, label}（rem）,
mood_default, post: {bloom, dof, grain, vignette}, layout: "left|right|center"（文案栏位置）, hotspot_style, notes}`。
风格预置：`server/app/site/presets/<id>.json`（第一版 3 个：`dark-showroom` 暗场展厅、`desert-field` 沙漠实战、
`blueprint` 军事蓝图），格式同 theme.json 加 `name/summary`。

## 7. 并行写节 + 统一检查（part D，`server/app/site/workers.py`、`review.py`）

复用 Canvas 精细模式的做法（`app.canvas.workers`、`app.canvas.review`）：**导入它们的通用部分，不复制、不修改它们**。
```python
@dataclass
class SiteContext:
    d: Path; plan: dict; theme: dict; assets: list[dict]; facts: dict; kit_api: list[dict]
    def page(self, section_ids: list[str], sources: dict) -> Path   # build_page 到 d/.pages/<uuid>/
def plan_groups(plan, sample_id) -> list[list[str]]                   # 每组 1–2 节，样板节不分组
def run_workers(sd, groups, sample_src, log=None) -> tuple[dict, list]   # 工具：check_section、render_stills(section, ps≤5)、submit
def global_review(sd, sources, groups, log=None) -> dict               # review/global.json，issue kind 加 camera_clip、
                                                                       # model_offscreen、hotspot_misplaced、text_over_model
```

## 8. 评估（part E，`server/app/site/evaluate.py`）
硬性：页面加载无 JS 错误；每节都有截图且不是空白（像素方差 > 阈值）；`dist/` 总大小 ≤ 40 MB、首屏需要下载的 ≤ 15 MB；
总三角形 ≤ 40 万、每帧 draw call ≤ 300；所有用到的资产 `deploy_ok` 或任务标记为仅本地。
建议：相机没有进入任何模型包围盒（按 plan 的相机路径采样 60 个点计算）；标注在画面内且不压住文案栏；文案不超长；
每个事实数字有出处。报告 `eval/report.json` + `report.md`（中文）。另附「许可证与署名」页 `dist/credits.html`，
列出每个模型的作者、链接、许可证和「已修改」说明（CC BY 要求）。

## 9. 接线、界面、部署、录屏（part F）
- `server/app/site/pipeline.py`：任务目录 `data/sites/<id>/`，`job.json` 结构和讲解视频的任务一致（steps、status、note），
  步骤 key：research, plan, assets, design, sample_review, sections, review, package, evaluate, record。启动恢复规则和讲解视频一样
  （启动钩子里把运行中的任务标为失败）。
- `server/app/site/api.py`：`router = APIRouter(prefix="/api/sites")`：创建、列表、详情、删除、`sample-review`、
  `files/{path}`（只读、路径校验）、`assets`（列表、Sketchfab 导入、上传）、`deploy`（POST，需要 `confirm: true`）、
  `record`。静态预览 `GET /sites/{id}/{path}` 只读 `dist/`。
- `main.py` 的可选模块列表加 `"site"`（一行），前端 `main.jsx` / `Layout.jsx` 加路由和导航（集成步骤做，因为这几个文件和别的 PR 有交集）。
- 前端：`web/src/pages/SitesPage.jsx`（新建：主题、brief、风格预置卡片、模型选择 = 素材库 + Sketchfab 链接导入、节数）、
  `web/src/pages/SitePage.jsx`（步骤、样张确认、iframe 预览、评估报告、部署按钮、录屏）。
- 部署：`deploy(site_id)`：boto3 上传 `dist/` 到新桶 `evp-sites-<账号>-us-east-1` 的 `<id>/` 前缀，CloudFront（OAC）一个分发服务所有站点；
  第一次部署创建桶和分发，之后只上传文件、做一次 invalidation。任何资产 `deploy_ok: false` 时拒绝部署并说明原因。
  这一部分只写代码和用 moto / mock 的测试，**不在验收里真实创建 AWS 资源**（真实部署等 Liang 确认）。
- 录屏：`record(site_id, seconds=30)`：`__seek` 逐帧截图 → FFmpeg MP4（1920×1080，30 fps），存到 `data/sites/<id>/record.mp4`，
  可以作为素材导入素材库。

## 10. 文件归属

| 部分 | 文件 | 测试 |
|---|---|---|
| A 资产 | `server/app/site/assets.py`、`infra/site/*` | `server/tests/test_site_assets.py` |
| B 规划 | `server/app/site/plan.py` | `server/tests/test_site_plan.py` |
| C 运行时 | `server/app/site/runtime/**`、`server/app/site/page.py`（build_page、render_stills、check_section） | `server/tests/test_site_runtime.py` |
| D 设计 + sub-agent + 检查 | `server/app/site/design.py`、`workers.py`、`review.py`、`presets/*` | `server/tests/test_site_design.py`、`test_site_workers.py` |
| E 评估 | `server/app/site/evaluate.py`、`credits` 生成函数（放在 evaluate.py） | `server/tests/test_site_evaluate.py` |
| F 接线 + 界面 + 部署 + 录屏 | `server/app/site/pipeline.py`、`api.py`、`deploy.py`、`record.py`、`__init__.py`、`web/src/pages/SitesPage.jsx`、`SitePage.jsx` | `server/tests/test_site_pipeline.py`、`test_site_api.py`、`test_site_deploy.py` |
| 集成 | `main.py`（加 "site"）、`main.jsx`、`Layout.jsx`、文档（`docs/SITE.md`、README、STUDIO、DESIGN 路线图）、跨部分修复 | 全套测试 + 真实生成 99A 网站 |

规则：只改自己的文件；需要别的部分的东西按本文件的签名写，测试里 monkeypatch。C 先交付的 `page.py` 是 D、E、F 都要用的，
在 C 完成前，D、E、F 用一个最小的假实现（同签名）。不改 `app/canvas/*`、`app/assets/*`、`app/mesh*`；需要它们改的写进报告。

## 11. 验收样例的模型（2026-12-04 在 Sketchfab 查到的可下载 CC 模型）

| 装备 | 模型 | 作者 | 许可证 | 面数 | uid |
|---|---|---|---|---|---|
| ZTZ-99A 主战坦克 | Chinese ZTZ-99A | 42manako | CC Attribution | 245,912 | 4599114a3a8946fa9e7c3ab8386739de |
| ZTZ-99A2 | ZTZ-99A2 | 42manako | CC Attribution | 215,772 | 6d0a293a050347fe81c405b7c0f21e64 |
| ZTL-11 突击车 | Chinese ZLT-11 | 42manako | CC Attribution | 189,874 | 48bbc0e9092045c0a990ef7afdab4a49 |
| 直-10 武装直升机 | Changhe Z-10 | 42manako | CC Attribution | 9,424 | 519df675d6c9482f8caae4b9ed6fa90a |
| ZTQ-15 轻型坦克 | PLA Light Main Battle Tank Type 15 | lhc526 | CC Attribution | 427,442 | e9863d7b5a474eb0800fc59e82f9ebd4 |

没有找到可下载 CC 模型的：ZBD-04A、PCL-181、PHL-16、直-20（只有 `Free Standard` 版本，按 §3.1 只能本地预览，不能部署）。
另有一个 `ZTQ-15 (Armored Warfare)` CC BY 模型，名字像游戏提取的资产，许可证来源存疑，不用。
下载需要 Liang 的 Sketchfab API token。
