"""Evaluation of a generated Cinematic 3D Website (docs/SITE_CONTRACT.md §8) and the credits page.

evaluate(site_dir, ...) runs every check on data/sites/<id>/ and writes eval/report.json and
eval/report.md (Chinese table), and dist/credits.html (write_credits). Each check is
{name, level, ok, value, threshold, detail}: level hard | soft | info; ok True / False, or None
when an input is missing (skipped). passed = no hard check failed. deployable = passed and every
used asset has deploy_ok (a job marked local-only passes the license gate but is not deployable).

Inputs (all optional; missing ones are read from the site dir):
- plan.json, theme.json, research/facts.json (or facts.json), job.json (local_only flag).
- assets: asset.json records (part A load_asset, or data/sites/_assets/<id>/asset.json).
- stills: page.render_stills(site_dir, shots, out_dir) → (paths, infos). Each info dict may carry
  section / p, errors (console / page errors) and renderer.info (render.triangles, render.calls).
  Without page.py the stills in eval/stills/ with eval/stills.json are reused.

Measurements:
- blank stills: grey-level variance of the still (downscaled to 320 px wide) ≤ BLANK_VAR.
- sizes: dist/ total bytes; first screen = files reachable from index.html (src / href / importmap
  and static JS imports, followed recursively) + every model / texture under dist/ (site.js
  preloads all assets before the first frame). dist/manifest.json {"initial": [...]} overrides it.
- triangles: max per-frame renderer.info.render.triangles over all stills, and the sum of the used
  assets' web.triangles; both must be ≤ MAX_TRIS. draw calls: max per-frame render.calls.
- camera path: CAM_SAMPLES points per section, linear between keys (the ease only changes speed
  along the path, not the path), tested against each section asset's bbox_m (+ placement offset
  from plan.scene.placements / section.placements, default the origin) grown by CAM_MARGIN m.
- hotspots: measured when the stills carry page.render_stills' DOM rects (each visible hotspot's
  dot and card, the copy column's text): dot on screen, card not cut by the viewport, neither over
  the copy text. A plan hotspot no still shows is projected with the measured camera
  (window.__cameraState) nearest to hotspot.at; without measurements, the part centre projected
  with the plan camera keys at p = hotspot.at (vertical fov, aspect W/H) must be inside the frame
  (|ndc| ≤ 0.95, in front) and outside the copy column (theme.layout left / right / center →
  COPY_BOX, overridable by theme.copy_box {x0, y0, x1, y1} as fractions). shots_for adds one
  still at each hotspot's `at`.
- hotspots_shown: every plan hotspot is visible (opacity >= HS_MIN_ALPHA, matched by label) in
  the measured still of its section at its `at`; the hotspots check alone only sees the labels
  that are visible, so a planned hotspot the page never shows used to pass.
- optional vision check (vision=True): one app.llm.ask_images call on the hotspot stills asking
  whether a hotspot label covers the copy column.
"""
from __future__ import annotations

import html
import json
import math
import re
from pathlib import Path
from typing import Callable

import numpy as np

SHOT_PS = (0.15, 0.5, 0.85)
BLANK_VAR = 25.0                 # grey-level variance (0..255 scale); a flat colour is ~0
MAX_DIST = 40 * 1024 * 1024
MAX_INITIAL = 15 * 1024 * 1024
MAX_TRIS = 400_000
MAX_CALLS = 300
CAM_SAMPLES = 60
CAM_MARGIN = 0.3
NDC_EDGE = 0.95
W, H = 1600, 900
BODY_MAX, HOTSPOT_MAX, HEADING_MAX = 120, 40, 40
COPY_BOX = {"left": (0.0, 0.0, 0.40, 1.0), "right": (0.60, 0.0, 1.0, 1.0),
            "center": (0.25, 0.55, 0.75, 1.0)}
MEASURED = ("camera", "hotspots", "copy", "viewport")
HS_MIN_ALPHA = 0.5               # a measured hotspot counts once it is at least half faded in
RECT_TOL = 2.0                   # px of slack for measured overlaps / viewport edges
SKY_BAND = 0.20                 # top fraction of a still measured as sky / background
SKY_P = 0.5                     # the still measured per section
SKY_DE = 12.0                   # max CIE76 ΔE between adjacent sections' sky colour
MODEL_EXT = {".glb", ".gltf", ".bin", ".ktx2", ".webp", ".png", ".jpg", ".jpeg", ".hdr", ".exr"}

LEVEL = {"js_errors": "hard", "stills": "hard", "dist_size": "hard", "initial_size": "hard",
         "triangles": "hard", "draw_calls": "hard", "deploy_ok": "hard",
         "camera_clip": "soft", "hotspots": "soft", "hotspots_shown": "soft", "text_length": "soft", "fact_sources": "soft",
         "vision_hotspot_copy": "soft", "sky_consistency": "soft"}
ZH = {"js_errors": "页面无 JS 错误", "stills": "每节截图非空白", "dist_size": "dist 总大小",
      "initial_size": "首屏下载大小", "triangles": "总三角形数", "draw_calls": "每帧 draw call",
      "deploy_ok": "资产许可证可部署", "camera_clip": "相机不进入模型", "hotspots": "标注在画面内且不压文案",
      "hotspots_shown": "计划标注按时显示",
      "text_length": "文案长度", "fact_sources": "数字有出处", "vision_hotspot_copy": "视觉检查：标注压文案",
      "sky_consistency": "相邻节天空色调一致"}


def _check(name, ok, value=None, threshold=None, detail=""):
    return {"name": name, "level": LEVEL[name], "ok": ok, "value": value,
            "threshold": threshold, "detail": detail}


def _skip(name, why, threshold=None):
    return _check(name, None, None, threshold, why)


def _json(p: Path, default=None):
    try:
        return json.loads(Path(p).read_text())
    except (OSError, ValueError):
        return default


def _mb(n: int) -> str:
    return f"{n / 1024 / 1024:.1f} MB"


# ---------- inputs

def used_asset_ids(plan: dict) -> list[str]:
    seen: list[str] = []
    for s in plan.get("sections") or []:
        for a in list(s.get("assets") or []) + [h.get("asset") for h in s.get("hotspots") or []]:
            if a and a not in seen:
                seen.append(a)
    return seen


def _load_asset(asset_id: str) -> dict | None:
    try:
        from .assets import load_asset  # part A
        return load_asset(asset_id)
    except Exception:  # noqa: BLE001 - part A missing or asset unknown: read the record directly
        from .. import pipeline
        return _json(pipeline.DATA / "sites" / "_assets" / asset_id / "asset.json")


def _assets_by_id(plan: dict, assets: list[dict] | None) -> dict[str, dict]:
    by = {a["id"]: a for a in assets or [] if a.get("id")}
    for aid in used_asset_ids(plan):
        if aid not in by:
            a = _load_asset(aid)
            if a:
                by[aid] = a
    return by


def _facts(d: Path, facts) -> dict[str, dict]:
    if facts is None:
        facts = _json(d / "research" / "facts.json") or _json(d / "facts.json") or {}
    items = facts.get("facts") if isinstance(facts, dict) and "facts" in facts else facts
    if isinstance(items, dict):
        return {k: (v if isinstance(v, dict) else {"claim": v}) for k, v in items.items()}
    return {f["id"]: f for f in items or [] if isinstance(f, dict) and f.get("id")}


def _local_only(d: Path, local_only: bool | None) -> bool:
    if local_only is not None:
        return bool(local_only)
    job = _json(d / "job.json", {}) or {}
    return bool(job.get("local_only") or (job.get("options") or {}).get("local_only"))


def shots_for(plan: dict) -> list[tuple[str, float]]:
    """SHOT_PS per section plus one shot at each hotspot's `at` (so the measured hotspot check
    sees the label at the moment the plan shows it)."""
    out = []
    for s in plan.get("sections") or []:
        ps = list(SHOT_PS)
        for h in s.get("hotspots") or []:
            try:
                at = round(min(1.0, max(0.0, float(h.get("at", 0.5)))), 3)
            except (TypeError, ValueError):
                continue
            if all(abs(at - q) > 1e-3 for q in ps):
                ps.append(at)
        out += [(s["id"], p) for p in sorted(ps)]
    return out


def _norm_infos(paths: list, infos: list, shots: list) -> list[dict]:
    """One dict per still: {path, section, p, errors: [str], triangles, calls}."""
    out = []
    for i, path in enumerate(paths):
        info = infos[i] if i < len(infos) and isinstance(infos[i], dict) else {}
        sec, p = shots[i] if i < len(shots) else (None, None)
        errs = []
        for k in ("errors", "page_errors", "pageerrors", "console"):
            for e in info.get(k) or []:
                if isinstance(e, dict):
                    if k == "console" and e.get("type") not in ("error", "pageerror"):
                        continue
                    errs.append(str(e.get("text") or e.get("message") or e))
                else:
                    errs.append(str(e))
        # page.render_stills: info = {calls, triangles (scene pass incl. shadow pass),
        # frame_calls, frame_triangles (whole frame incl. post passes), ...}
        r = info.get("info") if isinstance(info.get("info"), dict) else info
        tri = r.get("triangles")
        calls = r.get("calls")
        row = {"path": str(path) if path else None, "section": info.get("section", sec), "p": info.get("p", p),
               "errors": errs, "triangles": tri, "calls": calls,
               "frame_calls": r.get("frame_calls"), "frame_triangles": r.get("frame_triangles")}
        for k in MEASURED:  # page.render_stills measurements (camera state, DOM rects)
            if k in info:
                row[k] = info[k]
        out.append(row)
    for info in infos[len(paths):]:  # extra dicts: page errors not tied to a still
        if isinstance(info, dict):
            out.extend(_norm_infos([None], [info], [(None, None)]))
    return out


def get_stills(d: Path, plan: dict, render: Callable | None, log=None) -> list[dict] | None:
    shots = shots_for(plan)
    out_dir = d / "eval" / "stills"
    if render is None:
        try:
            from .page import render_stills as render  # part C
        except ImportError:
            render = None
    if render is not None and shots:
        out_dir.mkdir(parents=True, exist_ok=True)
        paths, infos = render(d, shots, out_dir, W, H)
        stills = _norm_infos(list(paths), list(infos or []), shots)
        (d / "eval" / "stills.json").write_text(json.dumps(stills, ensure_ascii=False, indent=2))
        return stills
    saved = _json(d / "eval" / "stills.json")
    if isinstance(saved, list):
        return saved
    if log:
        log("evaluate: no render_stills and no eval/stills.json; still checks skipped")
    return None


# ---------- hard checks

def check_js_errors(stills: list[dict] | None) -> dict:
    if stills is None:
        return _skip("js_errors", "没有截图结果（render_stills 不可用）", 0)
    errs = [e for s in stills for e in s.get("errors") or []]
    uniq = list(dict.fromkeys(errs))
    return _check("js_errors", not uniq, len(uniq), 0, "；".join(u[:160] for u in uniq[:5]) or "无")


def still_variance(path: Path) -> float:
    from PIL import Image
    with Image.open(path) as im:
        g = im.convert("L")
        if g.width > 320:
            g = g.resize((320, max(1, round(g.height * 320 / g.width))))
        return float(np.asarray(g, dtype=np.float32).var())


def check_stills(plan: dict, stills: list[dict] | None) -> dict:
    if stills is None:
        return _skip("stills", "没有截图结果（render_stills 不可用）", BLANK_VAR)
    ids = [s["id"] for s in plan.get("sections") or []]
    by: dict[str, list[float]] = {i: [] for i in ids}
    bad = []
    for s in stills:
        if not s.get("path") or s.get("section") not in by:
            continue
        p = Path(s["path"])
        if not p.exists():
            bad.append(f"{s['section']}@{s.get('p')}：文件不存在")
            continue
        v = still_variance(p)
        s["variance"] = round(v, 1)
        by[s["section"]].append(v)
        if v <= BLANK_VAR:
            bad.append(f"{s['section']}@{s.get('p')}：空白（方差 {v:.1f}）")
    missing = [i for i in ids if not by[i]]
    bad = [f"{i}：没有截图" for i in missing] + bad
    vals = [v for vs in by.values() for v in vs]
    return _check("stills", not bad and bool(ids), round(min(vals), 1) if vals else None,
                  BLANK_VAR, "；".join(bad[:8]) or f"{len(vals)} 张截图都不是空白")


_REF = re.compile(r"""(?:src|href)\s*=\s*["']([^"'#?]+)""", re.I)
_IMPORT = re.compile(r"""(?:import|export)\s*(?:[^"'();]*?\bfrom\s*)?["']([^"']+)["']|import\(\s*["']([^"']+)["']\s*\)""")
_IMPORTMAP = re.compile(r"""<script[^>]*type\s*=\s*["']importmap["'][^>]*>(.*?)</script>""", re.S | re.I)


def initial_files(dist: Path) -> set[Path]:
    """Files the first screen downloads (see module docstring)."""
    man = _json(dist / "manifest.json")
    if isinstance(man, dict) and isinstance(man.get("initial"), list):
        return {(dist / f).resolve() for f in man["initial"] if (dist / f).is_file()}
    index = dist / "index.html"
    if not index.is_file():
        return set()
    root = dist.resolve()
    seen: set[Path] = set()
    todo = [index.resolve()]
    imap: dict[str, str] = {}
    text = index.read_text(errors="ignore")
    for block in _IMPORTMAP.findall(text):
        try:
            imap.update((json.loads(block) or {}).get("imports") or {})
        except ValueError:
            pass

    def resolve(spec: str, base: Path) -> Path | None:
        if spec.startswith(("http:", "https:", "data:", "//")):
            return None
        for k, v in imap.items():
            if spec == k or (k.endswith("/") and spec.startswith(k)):
                spec = v + spec[len(k):]
                break
        else:
            if not spec.startswith((".", "/")):
                return None
        p = (root / spec.lstrip("/")) if spec.startswith("/") else (base.parent / spec)
        p = p.resolve()
        return p if p.is_file() and root in p.parents else None

    for v in imap.values():
        p = resolve(v, index) if not v.endswith("/") else None
        if p:
            todo.append(p)
    while todo:
        f = todo.pop()
        if f in seen:
            continue
        seen.add(f)
        if f.suffix not in (".html", ".js", ".mjs", ".css"):
            continue
        src = f.read_text(errors="ignore")
        specs = _REF.findall(src) if f.suffix == ".html" else []
        specs += [a or b for a, b in _IMPORT.findall(src)] if f.suffix != ".css" else []
        specs += re.findall(r"""url\(\s*["']?([^"')]+)""", src) if f.suffix in (".css", ".html") else []
        for s in specs:
            p = resolve(s if s.startswith(("/", ".")) or s in imap or any(
                k.endswith("/") and s.startswith(k) for k in imap) else "./" + s, f)
            if p and p not in seen and p.name != "credits.html":
                todo.append(p)
    seen |= {p.resolve() for p in dist.rglob("*") if p.is_file() and p.suffix.lower() in MODEL_EXT
             and "vendor" not in p.relative_to(dist).parts}
    return seen


def check_sizes(d: Path) -> tuple[dict, dict]:
    dist = d / "dist"
    if not (dist / "index.html").is_file():
        why = "没有 dist/index.html"
        return _skip("dist_size", why, _mb(MAX_DIST)), _skip("initial_size", why, _mb(MAX_INITIAL))
    files = [p for p in dist.rglob("*") if p.is_file()]
    total = sum(p.stat().st_size for p in files)
    init = initial_files(dist)
    ib = sum(p.stat().st_size for p in init)
    big = sorted(files, key=lambda p: -p.stat().st_size)[:3]
    det = "最大：" + "、".join(f"{p.relative_to(dist)} {_mb(p.stat().st_size)}" for p in big)
    return (_check("dist_size", total <= MAX_DIST, _mb(total), _mb(MAX_DIST), f"{len(files)} 个文件；{det}"),
            _check("initial_size", ib <= MAX_INITIAL, _mb(ib), _mb(MAX_INITIAL), f"首屏 {len(init)} 个文件"))


def check_budgets(plan: dict, assets: dict[str, dict], stills: list[dict] | None) -> tuple[dict, dict]:
    frame = [s for s in stills or [] if s.get("triangles") is not None]
    used = [assets[a] for a in used_asset_ids(plan) if a in assets]
    asset_tris = sum(int(((a.get("web") or {}).get("triangles")) or 0) for a in used)
    if frame:
        worst = max(frame, key=lambda s: s["triangles"])
        ft = int(worst["triangles"])
        tri = _check("triangles", ft <= MAX_TRIS and asset_tris <= MAX_TRIS, max(ft, asset_tris), MAX_TRIS,
                     f"每帧最多 {ft}（{worst.get('section')}@{worst.get('p')}）；资产 web.glb 合计 {asset_tris}")
    elif used:
        tri = _check("triangles", asset_tris <= MAX_TRIS, asset_tris, MAX_TRIS,
                     "没有 renderer.info，只按资产 web.glb 三角形合计")
    else:
        tri = _skip("triangles", "没有 renderer.info，也没有资产", MAX_TRIS)
    cs = [s for s in stills or [] if s.get("calls") is not None]
    if cs:
        worst = max(cs, key=lambda s: s["calls"])
        calls = _check("draw_calls", int(worst["calls"]) <= MAX_CALLS, int(worst["calls"]), MAX_CALLS,
                       f"场景 pass（含阴影）最多在 {worst.get('section')}@{worst.get('p')}；"
                       f"含后期的整帧最多 {max((int(s.get('frame_calls') or 0) for s in cs), default=0)}")
    else:
        calls = _skip("draw_calls", "没有 renderer.info", MAX_CALLS)
    return tri, calls


def check_deploy_ok(plan: dict, assets: dict[str, dict], local_only: bool) -> dict:
    ids = used_asset_ids(plan)
    bad = []
    for a in ids:
        m = assets.get(a)
        if m is None:
            bad.append(f"{a}：找不到资产记录")
        elif not m.get("deploy_ok"):
            bad.append(f"{a}：{m.get('license') or '未知许可证'} 不允许部署")
    if not bad:
        return _check("deploy_ok", True, len(ids), None, f"{len(ids)} 个资产都允许部署" if ids else "没有用到模型")
    if local_only:
        return _check("deploy_ok", True, len(bad), None, "任务标记为仅本地预览；" + "；".join(bad))
    return _check("deploy_ok", False, len(bad), 0, "；".join(bad))


# ---------- camera math

def _v(a) -> np.ndarray:
    return np.asarray(a, dtype=float)


def camera_at(keys: list[dict], p: float) -> dict:
    """Camera {pos, target, fov} at section progress p, linear between keys sorted by p."""
    ks = sorted(keys, key=lambda k: float(k.get("p", 0)))
    if not ks:
        raise ValueError("no camera keys")
    if p <= float(ks[0].get("p", 0)) or len(ks) == 1:
        k = ks[0]
        return {"pos": _v(k["pos"]), "target": _v(k["target"]), "fov": float(k.get("fov", 35))}
    for a, b in zip(ks, ks[1:]):
        pa, pb = float(a.get("p", 0)), float(b.get("p", 1))
        if p <= pb:
            t = 0.0 if pb <= pa else (p - pa) / (pb - pa)
            return {"pos": _v(a["pos"]) + t * (_v(b["pos"]) - _v(a["pos"])),
                    "target": _v(a["target"]) + t * (_v(b["target"]) - _v(a["target"])),
                    "fov": float(a.get("fov", 35)) + t * (float(b.get("fov", 35)) - float(a.get("fov", 35)))}
    k = ks[-1]
    return {"pos": _v(k["pos"]), "target": _v(k["target"]), "fov": float(k.get("fov", 35))}


def project(cam: dict, point, aspect: float = W / H) -> tuple[float, float, float] | None:
    """(sx, sy, depth): screen fractions (0..1, y down) of a world point; None behind the camera."""
    pos, f = cam["pos"], cam["target"] - cam["pos"]
    n = np.linalg.norm(f)
    if n < 1e-9:
        return None
    f = f / n
    up = np.array([0.0, 1.0, 0.0])
    r = np.cross(f, up)
    if np.linalg.norm(r) < 1e-9:  # looking straight up / down
        r = np.cross(f, np.array([0.0, 0.0, -1.0]))
    r = r / np.linalg.norm(r)
    u = np.cross(r, f)
    dv = _v(point) - pos
    z = float(dv @ f)
    if z <= 0.05:
        return None
    th = math.tan(math.radians(cam["fov"]) / 2)
    nx, ny = float(dv @ r) / (z * th * aspect), float(dv @ u) / (z * th)
    return (nx + 1) / 2, (1 - ny) / 2, z


def check_camera_clip(plan: dict, assets: dict[str, dict]) -> dict:
    """Placed model boxes come from plan.scene_boxes (plan.scene.placements: pos, rot_y, scale),
    the same helper plan validation uses."""
    from . import plan as P
    hits, sampled = [], 0
    for s in plan.get("sections") or []:
        keys = (s.get("camera") or {}).get("keys") or []
        placed = P.scene_boxes(plan, list(assets.values()), used=set(s.get("assets") or []))
        boxes = [(aid, _v(lo) - CAM_MARGIN, _v(hi) + CAM_MARGIN) for aid, (lo, hi) in placed.items()]
        if not keys or not boxes:
            continue
        inside = {}
        for i in range(CAM_SAMPLES):
            p = i / (CAM_SAMPLES - 1)
            pos = camera_at(keys, p)["pos"]
            sampled += 1
            for aid, lo, hi in boxes:
                if np.all(pos >= lo) and np.all(pos <= hi):
                    inside.setdefault(aid, []).append(round(p, 2))
        for aid, ps in inside.items():
            hits.append(f"{s['id']}：p {ps[0]}–{ps[-1]} 在 {aid} 包围盒内（{len(ps)}/{CAM_SAMPLES} 点）")
    if not sampled:
        return _skip("camera_clip", "没有带模型包围盒的相机路径", CAM_MARGIN)
    return _check("camera_clip", not hits, len(hits), 0, "；".join(hits[:6]) or f"采样 {sampled} 点都在包围盒外")


def copy_box(theme: dict) -> tuple[float, float, float, float]:
    cb = theme.get("copy_box")
    if isinstance(cb, dict):
        return (float(cb.get("x0", 0)), float(cb.get("y0", 0)), float(cb.get("x1", 1)), float(cb.get("y1", 1)))
    return COPY_BOX.get(theme.get("layout") or "left", COPY_BOX["left"])


# ---------- sky / background tone consistency

def srgb_to_lab(rgb) -> np.ndarray:
    """sRGB 0..255 (..., 3) -> CIE Lab (D65), same shape."""
    c = np.asarray(rgb, dtype=np.float64) / 255.0
    c = np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)
    m = np.array([[0.4124564, 0.3575761, 0.1804375],
                  [0.2126729, 0.7151522, 0.0721750],
                  [0.0193339, 0.1191920, 0.9503041]])
    xyz = c @ m.T / np.array([0.95047, 1.0, 1.08883])
    f = np.where(xyz > (6 / 29) ** 3, np.cbrt(xyz), xyz / (3 * (6 / 29) ** 2) + 4 / 29)
    return np.stack([116 * f[..., 1] - 16, 500 * (f[..., 0] - f[..., 1]),
                     200 * (f[..., 1] - f[..., 2])], axis=-1)


def lab_to_hex(lab) -> str:
    L, a, b = (float(x) for x in lab)
    fy = (L + 16) / 116
    f = np.array([fy + a / 500, fy, fy - b / 200])
    xyz = np.where(f > 6 / 29, f ** 3, 3 * (6 / 29) ** 2 * (f - 4 / 29)) * np.array([0.95047, 1.0, 1.08883])
    m = np.array([[3.2404542, -1.5371385, -0.4985314],
                  [-0.9692660, 1.8760108, 0.0415560],
                  [0.0556434, -0.2040259, 1.0572252]])
    c = np.clip(m @ xyz, 0, 1)
    c = np.where(c <= 0.0031308, 12.92 * c, 1.055 * c ** (1 / 2.4) - 0.055)
    return "#" + "".join(f"{round(float(v) * 255):02x}" for v in c)


def sky_lab(path, theme: dict | None = None, band: float = SKY_BAND) -> list[float]:
    """Mean Lab colour of the top `band` of a still (downscaled to 320 px wide), leaving out
    the copy column's x range when it reaches the top of the frame (its text is not sky)."""
    from PIL import Image
    with Image.open(path) as im:
        g = im.convert("RGB")
        if g.width > 320:
            g = g.resize((320, max(1, round(g.height * 320 / g.width))))
        a = np.asarray(g, dtype=np.float64)
    h, w = a.shape[:2]
    top = a[:max(1, round(h * band))]
    x0, y0, x1, _ = copy_box(theme or {})
    if y0 < band:
        keep = np.ones(w, dtype=bool)
        keep[int(x0 * w):int(math.ceil(x1 * w))] = False
        if keep.any():
            top = top[:, keep]
    return [round(float(v), 2) for v in srgb_to_lab(top.reshape(-1, 3)).mean(axis=0)]


def delta_e(a, b) -> float:
    """CIE76 ΔE between two Lab colours."""
    return float(np.linalg.norm(np.asarray(a, dtype=np.float64) - np.asarray(b, dtype=np.float64)))


def sky_drift(paths: dict, theme: dict | None = None, max_de: float = SKY_DE) -> dict:
    """paths = {section id: still at p = SKY_P} in scroll order. Returns {lab: {id: [L,a,b]},
    median: [L,a,b] (per-channel site median), median_hex, pairs: [{a, b, de}] for adjacent
    sections, drift: the pairs with de > max_de (the later section `b` should change)}."""
    lab = {sid: sky_lab(p, theme) for sid, p in paths.items() if p and Path(p).exists()}
    ids = list(lab)
    med = [round(float(v), 2) for v in np.median(np.array([lab[i] for i in ids]), axis=0)] if ids else None
    pairs = [{"a": a, "b": b, "de": round(delta_e(lab[a], lab[b]), 1)} for a, b in zip(ids, ids[1:])]
    return {"lab": lab, "median": med, "median_hex": lab_to_hex(med) if med else None,
            "pairs": pairs, "drift": [q for q in pairs if q["de"] > max_de], "threshold": max_de}


def check_sky_consistency(plan: dict, theme: dict, stills: list[dict] | None, max_de: float = SKY_DE) -> dict:
    if stills is None:
        return _skip("sky_consistency", "没有截图结果（render_stills 不可用）", max_de)
    paths = {}
    for s in plan.get("sections") or []:
        best = None
        for st in stills:
            if st.get("section") == s["id"] and st.get("path") and st.get("p") is not None:
                if best is None or abs(float(st["p"]) - SKY_P) < abs(float(best["p"]) - SKY_P):
                    best = st
        if best is not None:
            paths[s["id"]] = best["path"]
    if len(paths) < 2:
        return _skip("sky_consistency", "少于两节截图", max_de)
    r = sky_drift(paths, theme, max_de)
    worst = max((q["de"] for q in r["pairs"]), default=0.0)
    det = "；".join(f"{q['a']}→{q['b']} ΔE {q['de']}" for q in r["pairs"])
    return _check("sky_consistency", not r["drift"], worst, max_de,
                  f"顶部 {round(SKY_BAND * 100)}% 平均色（Lab）相邻节 {det}；站点中位色 {r['median_hex']}")


def project_measured(cam: dict, point) -> tuple[float, float, float] | None:
    """Like project(), with a measured camera state (window.__cameraState(): viewMatrix and
    projMatrix as 16 column-major numbers, three.js Matrix4.elements). None when not usable or
    the point is behind the camera."""
    try:
        V = np.asarray(cam["viewMatrix"], dtype=float).reshape(4, 4).T
        Pm = np.asarray(cam["projMatrix"], dtype=float).reshape(4, 4).T
    except (KeyError, TypeError, ValueError):
        return None
    view = V @ np.append(_v(point), 1.0)
    clip = Pm @ view
    if clip[3] <= 1e-6 or -view[2] <= 0.05:
        return None
    nx, ny = clip[0] / clip[3], clip[1] / clip[3]
    return float((nx + 1) / 2), float((1 - ny) / 2), float(-view[2])


def _rect_frac(r: dict | None, vp: dict) -> tuple[float, float, float, float] | None:
    if not isinstance(r, dict):
        return None
    w, h = float(vp.get("w") or W), float(vp.get("h") or H)
    return (r["x0"] / w, r["y0"] / h, r["x1"] / w, r["y1"] / h)


def _overlap(a: dict, b: dict, tol: float = RECT_TOL) -> bool:
    return (min(a["x1"], b["x1"]) - max(a["x0"], b["x0"]) > tol
            and min(a["y1"], b["y1"]) - max(a["y0"], b["y0"]) > tol)


def _copy_rect(still: dict) -> dict | None:
    c = still.get("copy") or {}
    return c.get("text") or c.get("panel")


def measured_hotspot_problems(still: dict) -> list[tuple[str, str]]:
    """[(label, problem)] for the visible (opacity >= HS_MIN_ALPHA) hotspots measured in one still:
    dot off screen, card cut by the viewport edge, dot or card over the copy text."""
    vp = still.get("viewport") or {"w": W, "h": H}
    vw, vh = float(vp.get("w") or W), float(vp.get("h") or H)
    copy = _copy_rect(still)
    out = []
    for hs in still.get("hotspots") or []:
        if float(hs.get("opacity") or 0) < HS_MIN_ALPHA or not hs.get("dot"):
            continue
        label, dot, card = hs.get("label") or "?", hs["dot"], hs.get("card")
        cx, cy = (dot["x0"] + dot["x1"]) / 2, (dot["y0"] + dot["y1"]) / 2
        where = f"p={still.get('p')}"
        if not (0 <= cx <= vw and 0 <= cy <= vh):
            out.append((label, f"出画（实测 {where}，点 {cx / vw:.2f}, {cy / vh:.2f}）"))
            continue
        if card and (card["x0"] < -RECT_TOL or card["y0"] < -RECT_TOL
                     or card["x1"] > vw + RECT_TOL or card["y1"] > vh + RECT_TOL):
            out.append((label, f"卡片被画面边缘裁切（实测 {where}，卡片 x {card['x0']:.0f}–{card['x1']:.0f}px，"
                               f"y {card['y0']:.0f}–{card['y1']:.0f}px，画面 {vw:.0f}×{vh:.0f}）"))
        if copy and (_overlap(dot, copy) or (card and _overlap(card, copy))):
            out.append((label, f"压住文案栏（实测 {where}，文案 x {copy['x0'] / vw:.2f}–{copy['x1'] / vw:.2f}）"))
    return out


def _measured_by_section(stills: list[dict] | None) -> dict[str, list[dict]]:
    by: dict[str, list[dict]] = {}
    for st in stills or []:
        if st.get("section") is not None and isinstance(st.get("hotspots"), list):
            by.setdefault(st["section"], []).append(st)
    return by


def _same_label(a, b) -> bool:
    a, b = (a or "").strip(), (b or "").strip()
    return bool(a and b) and (a == b or a in b or b in a)


def hotspot_problems(plan: dict, theme: dict, assets: dict[str, dict],
                     stills: list[dict] | None = None) -> tuple[int, list[tuple[str, str]]]:
    """(number of hotspots, [(section id, problem)]). Shared by check_hotspots and the global review.

    With measured stills (page.render_stills: per-still DOM rects of the visible hotspot dots and
    cards and of the copy column) every hotspot visible in a still of its section is checked on
    those rects: on screen, card not cut by the viewport, not over the copy text. A plan hotspot
    no still shows is projected with the measured camera (window.__cameraState) of the still of
    its section nearest to hotspot.at, against the measured copy rect; without that, with the
    plan camera keys at hotspot.at (the original projection) against the measured copy text rect
    of the nearest still, or the theme's copy box without measurements."""
    from . import plan as P
    edge = (1 - NDC_EDGE) / 2
    bad, n = [], 0
    meas = _measured_by_section(stills)
    for s in plan.get("sections") or []:
        keys = (s.get("camera") or {}).get("keys") or []
        sm = meas.get(s["id"]) or []
        seen: dict[str, str] = {}  # measured label -> first problem ("" = fine)
        for st in sorted(sm, key=lambda x: float(x.get("p") or 0)):
            probs = dict(measured_hotspot_problems(st))
            for hs in st.get("hotspots") or []:
                lb = hs.get("label") or "?"
                if float(hs.get("opacity") or 0) < HS_MIN_ALPHA:
                    continue
                if lb in probs and not seen.get(lb):
                    seen[lb] = probs[lb]
                else:
                    seen.setdefault(lb, "")
        plan_labels = [h.get("label") for h in s.get("hotspots") or []]
        # labels the section code added on its own (not in the plan) are checked too
        for lb, msg in seen.items():
            if not any(_same_label(lb, pl) for pl in plan_labels):
                n += 1
                if msg:
                    bad.append((s["id"], f"{s['id']}/{lb}：{msg}"))
        for h in s.get("hotspots") or []:
            n += 1
            tag = f"{s['id']}/{h.get('label') or h.get('part')}"
            hit = next((lb for lb in seen if _same_label(lb, h.get("label"))), None)
            if hit is not None:
                if seen[hit]:
                    bad.append((s["id"], f"{tag}：{seen[hit]}"))
                continue
            meta = assets.get(h.get("asset")) or {}
            part = next((q for q in meta.get("parts") or [] if q.get("name") == h.get("part")), None)
            at = float(h.get("at", 0.5))
            cams = [st for st in sm if isinstance(st.get("camera"), dict)]
            if part is not None and part.get("center_m") is not None and cams:
                st = min(cams, key=lambda x: abs(float(x.get("p") or 0) - at))
                pt = _v(P.place_point(plan, h["asset"], part["center_m"]))
                sp = project_measured(st["camera"], pt)
                if sp is not None or "viewMatrix" in st["camera"]:
                    cb = _rect_frac(_copy_rect(st), st.get("viewport") or {}) or copy_box(theme)
                    where = f"实测相机 p={st.get('p')}"
                    if sp is None:
                        bad.append((s["id"], f"{tag}：在相机后面（{where}）"))
                        continue
                    x, y, _ = sp
                    if not (edge <= x <= 1 - edge and edge <= y <= 1 - edge):
                        bad.append((s["id"], f"{tag}：出画（{where}，{x:.2f}, {y:.2f}）"))
                    elif cb[0] <= x <= cb[2] and cb[1] <= y <= cb[3]:
                        bad.append((s["id"], f"{tag}：压住文案栏（{where}，屏幕 {x:.2f}, {y:.2f}；"
                                             f"文案栏 x {cb[0]:.2f}–{cb[2]:.2f}）"))
                    continue
            if not keys or part is None or part.get("center_m") is None:
                bad.append((s["id"], f"{tag}：找不到部件或相机"))
                continue
            # the measured copy text rect (nearest still) beats the theme's whole-column box
            rects = [(st, _rect_frac(_copy_rect(st), st.get("viewport") or {})) for st in sm]
            rects = [(st, r) for st, r in rects if r]
            if rects:
                box = min(rects, key=lambda x: abs(float(x[0].get("p") or 0) - at))[1]
            else:
                box = copy_box(theme)
            pt = _v(P.place_point(plan, h["asset"], part["center_m"]))
            sp = project(camera_at(keys, at), pt)
            if sp is None:
                bad.append((s["id"], f"{tag}：在相机后面（p={at}）"))
                continue
            x, y, _ = sp
            if not (edge <= x <= 1 - edge and edge <= y <= 1 - edge):
                bad.append((s["id"], f"{tag}：出画（{x:.2f}, {y:.2f}）"))
            elif box[0] <= x <= box[2] and box[1] <= y <= box[3]:
                bad.append((s["id"], f"{tag}：压住文案栏（屏幕 {x:.2f}, {y:.2f}；文案栏 x {box[0]:.2f}–{box[2]:.2f}）"))
    return n, bad


def check_hotspots(plan: dict, theme: dict, assets: dict[str, dict], stills: list[dict] | None = None) -> dict:
    n, bad = hotspot_problems(plan, theme, assets, stills)
    if not n:
        return _skip("hotspots", "没有标注")
    how = "按截图实测" if _measured_by_section(stills) else "按计划相机投影"
    return _check("hotspots", not bad, len(bad), 0,
                  "；".join(m for _, m in bad[:6]) or f"{n} 个标注都在画面内、不压文案（{how}）")


def hotspots_shown_problems(plan: dict, stills: list[dict] | None) -> tuple[int, int, list[tuple[str, str]]]:
    """(plan hotspots, of them measured, [(section id, problem)]): every plan hotspot must be
    visible (opacity >= HS_MIN_ALPHA, label matched) in the measured still of its section at its
    `at` (shots_for adds that still). Hotspots without such a still are not counted as measured.
    Shared by check_hotspots_shown and the global review."""
    meas = _measured_by_section(stills)
    n = m = 0
    bad = []
    for s in plan.get("sections") or []:
        sm = meas.get(s["id"]) or []
        for h in s.get("hotspots") or []:
            n += 1
            try:
                at = round(min(1.0, max(0.0, float(h.get("at", 0.5)))), 3)
            except (TypeError, ValueError):
                continue
            st = next((x for x in sm if x.get("p") is not None and abs(float(x["p"]) - at) <= 1e-3), None)
            if st is None:
                continue
            m += 1
            lb = h.get("label") or h.get("part") or "?"
            ops = [float(q.get("opacity") or 0) for q in st.get("hotspots") or [] if _same_label(q.get("label"), h.get("label"))]
            if not ops or max(ops) < HS_MIN_ALPHA:
                seen = f"不透明度 {max(ops):.2f}" if ops else "画面里没有这个标注"
                bad.append((s["id"], f"{s['id']}/{lb}：在 p={at} 没有显示（{seen}，需要 ≥ {HS_MIN_ALPHA}）"))
    return n, m, bad


def check_hotspots_shown(plan: dict, stills: list[dict] | None) -> dict:
    n, m, bad = hotspots_shown_problems(plan, stills)
    if not n:
        return _skip("hotspots_shown", "没有标注")
    if not m:
        return _skip("hotspots_shown", "没有在标注时刻实测的截图", 0)
    return _check("hotspots_shown", not bad, len(bad), 0,
                  "；".join(x for _, x in bad[:6]) or f"{m} 个标注在各自的时刻都显示了")


def _len(t) -> int:
    return len(re.sub(r"\s+", "", str(t or "")))


def check_text_length(plan: dict) -> dict:
    bad = []
    for s in plan.get("sections") or []:
        if _len(s.get("heading")) > HEADING_MAX:
            bad.append(f"{s['id']} 标题 {_len(s.get('heading'))} 字")
        if _len(s.get("body")) > BODY_MAX:
            bad.append(f"{s['id']} 正文 {_len(s.get('body'))} 字")
        for h in s.get("hotspots") or []:
            if _len(h.get("text")) > HOTSPOT_MAX:
                bad.append(f"{s['id']} 标注「{h.get('label')}」{_len(h.get('text'))} 字")
    return _check("text_length", not bad, len(bad), f"标题 {HEADING_MAX} / 正文 {BODY_MAX} / 标注 {HOTSPOT_MAX}",
                  "；".join(bad[:6]) or "都不超长")


# Digit runs that are part of a designation (Latin letter right before, optionally a hyphen) are names.
_NUM = re.compile(r"(?<![A-Za-z\d.\-])(?<![A-Za-z]-)\d+(?:[.,]\d+)*")


def numbers_without_about(text: str) -> list[str]:
    out = []
    for m in _NUM.finditer(str(text or "")):
        if "约" not in text[max(0, m.start() - 3):m.start()]:
            out.append(m.group())
    return out


def check_fact_sources(plan: dict, facts: dict[str, dict]) -> dict:
    bad = []

    def ok_ids(ids) -> bool:
        ids = [i for i in ids or [] if i]
        return bool(ids) and all(i in facts and facts[i].get("source_url") for i in ids)

    for s in plan.get("sections") or []:
        sec_ok = ok_ids(s.get("facts"))
        for i in s.get("facts") or []:
            if i not in facts:
                bad.append(f"{s['id']}：事实 {i} 不存在")
            elif not facts[i].get("source_url"):
                bad.append(f"{s['id']}：事实 {i} 没有出处链接")
        texts = [("正文", s.get("body"))] + [(f"标注「{h.get('label')}」", h.get("text")) for h in s.get("hotspots") or []]
        for where, t in texts:
            nums = numbers_without_about(t or "")
            if nums and not sec_ok:
                bad.append(f"{s['id']} {where}：数字 {'、'.join(nums[:3])} 没有出处")
        for row in s.get("specs") or []:
            if numbers_without_about(str(row.get("v") or "")) and not ok_ids([row.get("fact")]):
                bad.append(f"{s['id']} 参数「{row.get('k')}」：没有出处（fact={row.get('fact')}）")
    bad = list(dict.fromkeys(bad))
    return _check("fact_sources", not bad, len(bad), 0, "；".join(bad[:6]) or "数字都有出处或标了「约」")


VISION_SYSTEM = """You check screenshots of a scroll-driven 3D website. Each screenshot has a copy column
(heading and body text) and may have hotspot labels pinned to parts of a 3D model. Report only real
problems where a hotspot label or its leader line overlaps or covers the copy column text so that
the text is hard to read. Reply with JSON only: {"issues": [{"image": <1-based index>, "detail": "..."}]}"""


def check_vision(stills: list[dict] | None, plan: dict, ask_images: Callable | None = None) -> dict:
    with_h = {s["id"] for s in plan.get("sections") or [] if s.get("hotspots")}
    pick = [s for s in stills or [] if s.get("section") in with_h and s.get("path") and Path(s["path"]).exists()]
    if not pick:
        return _skip("vision_hotspot_copy", "没有带标注的截图")
    pick = pick[:8]
    if ask_images is None:
        from ..llm import ask_images
    names = "\n".join(f"{i}. {s['section']} p={s.get('p')}" for i, s in enumerate(pick, 1))
    txt = ask_images(VISION_SYSTEM, f"Screenshots in order:\n{names}\nReturn the JSON.",
                     [Path(s["path"]).read_bytes() for s in pick], max_tokens=1500)
    m = re.search(r"\{.*\}", txt or "", re.S)
    issues = (json.loads(m.group()) if m else {}).get("issues") or []
    det = []
    for it in issues:
        i = int(it.get("image", 0)) - 1
        tag = f"{pick[i]['section']}@{pick[i].get('p')}" if 0 <= i < len(pick) else "?"
        det.append(f"{tag}：{it.get('detail', '')}"[:160])
    return _check("vision_hotspot_copy", not issues, len(issues), 0, "；".join(det[:6]) or f"{len(pick)} 张都没有问题")


# ---------- credits page

def _modified_note(a: dict) -> str:
    web = a.get("web") or {}
    if not web.get("file"):
        return "未修改"
    bits = []
    raw_t, web_t = (a.get("raw") or {}).get("triangles"), web.get("triangles")
    if raw_t and web_t and web_t < raw_t:
        bits.append(f"减面（{raw_t:,} → {web_t:,} 三角形）")
    if web.get("meshopt") or web.get("draco"):
        bits.append("网格压缩（" + ("meshopt" if web.get("meshopt") else "Draco") + "）")
    if web.get("textures"):
        bits.append(f"贴图转 {str(web['textures']).upper()}")
    bits.append("缩放到真实尺寸并重新定向")
    return "已修改：" + "、".join(bits)


def _asset_url(a: dict) -> str:
    if a.get("url"):
        return a["url"]
    if a.get("source") == "sketchfab" and a.get("uid"):
        return f"https://sketchfab.com/3d-models/{a['uid']}"
    return ""


def credits_html(plan: dict, assets: list[dict], theme: dict | None = None) -> str:
    pal = (theme or {}).get("palette") or {}
    bg, ink, dim, acc = (pal.get("bg", "#0b0d10"), pal.get("ink", "#e8e8e8"),
                         pal.get("dim", "#9aa0a6"), pal.get("accent", "#6cb4ff"))
    e = html.escape

    def link(url, text):
        return f'<a href="{e(url)}" rel="noopener">{e(text)}</a>' if url else e(text)

    rows = []
    for a in assets:
        rows.append(
            "<tr>"
            f"<td>{link(_asset_url(a), a.get('name') or a.get('id'))}</td>"
            f"<td>{link(a.get('author_url') or '', a.get('author') or '未知')}</td>"
            f"<td>{link(a.get('license_url') or '', a.get('license') or '未知')}</td>"
            f"<td>{e(_modified_note(a))}</td>"
            f"<td class=attr>{e(a.get('attribution') or '')}</td>"
            "</tr>")
    table = ("<table><thead><tr><th>模型</th><th>作者</th><th>许可证</th><th>修改说明</th><th>署名</th></tr></thead>"
             f"<tbody>{''.join(rows)}</tbody></table>") if rows else "<p>本站没有使用第三方 3D 模型。</p>"
    title = e(plan.get("title") or "")
    return f"""<!doctype html>
<html lang="zh">
<head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>许可证与署名 · {title}</title>
<style>
body{{margin:0;padding:48px 6vw;background:{e(bg)};color:{e(ink)};font:15px/1.6 system-ui,"PingFang SC","Noto Sans CJK SC",sans-serif}}
h1{{font-size:1.6rem;margin:0 0 .4em}} p.dim,td.attr{{color:{e(dim)}}} a{{color:{e(acc)}}}
table{{border-collapse:collapse;width:100%;margin-top:1.2em}} th,td{{text-align:left;padding:.55em .7em;border-bottom:1px solid {e(dim)}44;vertical-align:top}}
</style></head>
<body>
<h1>许可证与署名</h1>
<p class=dim>{title}　·　<a href="index.html">返回网站</a></p>
{table}
<p class=dim>为了在网页上流畅显示，模型经过减面、压缩和尺寸调整，这些都属于对原作品的修改；原作品及其许可证见上表链接。
网页运行时使用 three.js 0.178.0（MIT 许可证）。</p>
</body></html>
"""


def write_credits(site_dir: Path, plan: dict, assets: list[dict], theme: dict | None = None) -> Path:
    """dist/credits.html listing every used asset (author, link, license, 'modified' note)."""
    out = Path(site_dir) / "dist" / "credits.html"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(credits_html(plan, assets, theme))
    return out


# ---------- entry point

def evaluate(site_dir: Path, *, plan: dict | None = None, theme: dict | None = None,
             assets: list[dict] | None = None, facts=None, local_only: bool | None = None,
             render: Callable | None = None, vision: bool = False, ask_images: Callable | None = None,
             log=None) -> dict:
    """Run every check on site dir d (data/sites/<id>/); writes dist/credits.html, eval/report.json
    and eval/report.md and returns {passed, deployable, failed, soft_failed, skipped, checks}.
    An exception inside one check is recorded on it, never raised."""
    d = Path(site_dir)
    plan = plan if plan is not None else _json(d / "plan.json", {}) or {}
    theme = theme if theme is not None else _json(d / "theme.json", {}) or {}
    by_id = _assets_by_id(plan, assets)
    used = [by_id[a] for a in used_asset_ids(plan) if a in by_id]
    fx = _facts(d, facts)
    lo = _local_only(d, local_only)
    write_credits(d, plan, used, theme)
    try:
        stills = get_stills(d, plan, render, log)
        render_err = ""
    except Exception as e:  # noqa: BLE001 - a broken render is itself a finding
        stills, render_err = None, f"截图出错：{e}"[:300]

    sizes = budgets = None

    def _sizes(i):
        nonlocal sizes
        sizes = sizes or check_sizes(d)
        return sizes[i]

    def _budgets(i):
        nonlocal budgets
        budgets = budgets or check_budgets(plan, by_id, stills)
        return budgets[i]

    def _err_or(name, fn):
        return (lambda: _skip(name, render_err)) if render_err else fn

    runs = [
        ("js_errors", _err_or("js_errors", lambda: check_js_errors(stills))),
        ("stills", _err_or("stills", lambda: check_stills(plan, stills))),
        ("dist_size", lambda: _sizes(0)),
        ("initial_size", lambda: _sizes(1)),
        ("triangles", lambda: _budgets(0)),
        ("draw_calls", lambda: _budgets(1)),
        ("deploy_ok", lambda: check_deploy_ok(plan, by_id, lo)),
        ("camera_clip", lambda: check_camera_clip(plan, by_id)),
        ("hotspots", lambda: check_hotspots(plan, theme, by_id, stills)),
        ("hotspots_shown", _err_or("hotspots_shown", lambda: check_hotspots_shown(plan, stills))),
        ("text_length", lambda: check_text_length(plan)),
        ("fact_sources", lambda: check_fact_sources(plan, fx)),
        ("sky_consistency", _err_or("sky_consistency", lambda: check_sky_consistency(plan, theme, stills))),
        ("vision_hotspot_copy", (lambda: check_vision(stills, plan, ask_images)) if vision
         else (lambda: _skip("vision_hotspot_copy", "未开启"))),
    ]
    checks = []
    for name, fn in runs:
        try:
            checks.append(fn())
        except Exception as e:  # noqa: BLE001 - one broken measurement must not stop the report
            checks.append(_check(name, None, None, None, f"检查出错：{e}"[:300]))
    failed = [c["name"] for c in checks if c["level"] == "hard" and c["ok"] is False]
    all_deploy_ok = all(by_id.get(a, {}).get("deploy_ok") for a in used_asset_ids(plan))
    report = {
        "passed": not failed, "deployable": not failed and all_deploy_ok, "local_only": lo,
        "failed": failed,
        "soft_failed": [c["name"] for c in checks if c["level"] == "soft" and c["ok"] is False],
        "skipped": [c["name"] for c in checks if c["ok"] is None],
        "checks": checks, "credits": "dist/credits.html",
    }
    out = d / "eval"
    out.mkdir(parents=True, exist_ok=True)
    (out / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2))
    (out / "report.md").write_text(report_md(report))
    if log:
        log(f"evaluate: {'通过' if report['passed'] else '未通过'} {failed or ''}")
    return report


def _fmt(v):
    if v is None:
        return "—"
    if isinstance(v, (list, tuple)):
        return " ~ ".join(_fmt(x) for x in v)
    return str(v)


def report_md(report: dict) -> str:
    lvl = {"hard": "必须", "soft": "建议", "info": "参考"}
    mark = {True: "✅ 通过", False: "❌ 未通过", None: "⏭ 跳过"}
    lines = ["# 网站评估报告", "",
             f"结论：{'通过' if report['passed'] else '未通过'}"
             + (f"（必须项未通过：{'、'.join(ZH.get(n, n) for n in report['failed'])}）" if report["failed"] else ""),
             "",
             f"可以部署：{'是' if report.get('deployable') else '否'}"
             + ("（任务标记为仅本地预览）" if report.get("local_only") else ""), ""]
    if report.get("soft_failed"):
        lines += [f"建议项未通过：{'、'.join(ZH.get(n, n) for n in report['soft_failed'])}", ""]
    lines += ["| 检查项 | 级别 | 结果 | 实测 | 阈值 | 说明 |", "|---|---|---|---|---|---|"]
    for c in report["checks"]:
        det = str(c.get("detail") or "").replace("|", "\\|").replace("\n", " ")
        lines.append(f"| {ZH.get(c['name'], c['name'])}（{c['name']}） | {lvl[c['level']]} | "
                     f"{mark[c['ok']]} | {_fmt(c['value'])} | {_fmt(c['threshold'])} | {det} |")
    lines += ["", "许可证与署名页：`dist/credits.html`"]
    return "\n".join(lines) + "\n"
