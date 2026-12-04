"""Site assets (docs/SITE_CONTRACT.md 3): import 3D models, check their licence, normalise them
to real size and compress them for the web.

    import_sketchfab(uid_or_url, token, real_size_m=None, log=None) -> asset dict
    import_glb(path, meta, log=None)                                 -> asset dict (library / upload / mesh)
    import_library(library_id, meta=None, log=None)                  -> asset dict (app.assets model)
    optimize(asset_id, budget_tris=None, log=None)                   -> asset dict (web.glb, parts, thumb)
    set_real_size(asset_id, real_size_m, log=None)                   -> asset dict (re-optimised)
    load_asset(asset_id) / list_assets()
    check_license(meta) -> (allow_import, allow_deploy, reason)
    read_token() -> Sketchfab API token or ""

Each asset lives in data/sites/_assets/<asset_id>/: asset.json, raw.glb (as downloaded),
web.glb (normalised: +Y up, +Z forward, base centred on the origin at y = 0, metres;
meshopt-compressed, WebP textures), thumb.jpg + turntable.mp4 (clay turntable from
app.previs.assets_build). The heavy lifting is infra/site/glb_tool.mjs (gltf-transform +
meshoptimizer + sharp, installed by infra/site/setup.sh). Nothing runs at import time.
The Sketchfab token is never logged or written anywhere.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import unicodedata
import urllib.error
import urllib.request
from pathlib import Path

from .. import pipeline

REPO = Path(__file__).resolve().parents[3]
GLB_TOOL = REPO / "infra" / "site" / "glb_tool.mjs"
NODE = os.environ.get("NODE", "node")
API = "https://api.sketchfab.com/v3"
HERO_TRIS = 150_000
PROP_TRIS = 30_000
MAX_TEXTURE = 2048
SIZE_AXES = ("length", "width", "height", "diameter")
SOURCES = ("sketchfab", "library", "upload", "mesh")
ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,79}$")
UID_RE = re.compile(r"([0-9a-f]{32})", re.I)
_locks: dict[str, threading.Lock] = {}
_locks_guard = threading.Lock()

# canonical licence kinds: (allow import, allow deploy, short name, url)
_KINDS = {
    "by": (True, True, "CC BY", "https://creativecommons.org/licenses/by/{v}/"),
    "by-sa": (True, True, "CC BY-SA", "https://creativecommons.org/licenses/by-sa/{v}/"),
    "cc0": (True, True, "CC0", "https://creativecommons.org/publicdomain/zero/1.0/"),
    "standard": (True, False, "", ""),  # Sketchfab Free Standard / Standard / Editorial
    "nc-nd": (False, False, "", ""),     # anything NonCommercial or NoDerivs
}


class AssetError(ValueError):
    """Bad input, refused licence, failed download or failed optimisation."""


def _say(log, msg: str) -> None:
    if log:
        log(msg)


def root() -> Path:
    return pipeline.DATA / "sites" / "_assets"


def _dir(asset_id: str) -> Path:
    if not isinstance(asset_id, str) or not ID_RE.match(asset_id):
        raise KeyError(asset_id)
    return root() / asset_id


def _lock(asset_id: str) -> threading.Lock:
    with _locks_guard:
        return _locks.setdefault(asset_id, threading.Lock())


def _write(d: Path, rec: dict) -> None:
    tmp = d / f".asset.{os.getpid()}.{threading.get_ident()}.tmp"
    tmp.write_text(json.dumps(rec, ensure_ascii=False, indent=1))
    tmp.replace(d / "asset.json")


def load_asset(asset_id: str) -> dict:
    """asset.json of one asset; KeyError when the id is malformed or unknown."""
    p = _dir(asset_id) / "asset.json"
    if not p.is_file():
        raise KeyError(asset_id)
    return json.loads(p.read_text())


def list_assets() -> list[dict]:
    out = []
    if root().is_dir():
        for p in sorted(root().glob("*/asset.json")):
            try:
                out.append(json.loads(p.read_text()))
            except (OSError, ValueError):
                continue
    return out


def slug(s: str) -> str:
    s = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")[:40].strip("-")


# ---------------------------------------------------------------- licence

def _license_label(meta: dict) -> tuple[str, str, str]:
    """(label, slug, url) from a Sketchfab model JSON or an asset record."""
    lic = meta.get("license")
    if isinstance(lic, dict):
        return (str(lic.get("label") or lic.get("fullName") or ""), str(lic.get("slug") or ""),
                str(lic.get("url") or ""))
    return str(lic or ""), "", str(meta.get("license_url") or "")


def license_kind(label: str, lslug: str = "") -> str:
    """by | by-sa | cc0 | standard | nc-nd | "" (unknown) from a licence label or slug.

    Accepts Sketchfab labels ("CC Attribution-ShareAlike"), short forms ("CC BY-SA 4.0",
    "cc-by") and slugs ("by-nc")."""
    t = f"{label} {lslug}".lower().replace("_", "-")
    t = re.sub(r"\s+", " ", t.replace("attribution", "by").replace("sharealike", "sa")
               .replace("share-alike", "sa").replace("noncommercial", "nc").replace("non-commercial", "nc")
               .replace("noderivatives", "nd").replace("noderivs", "nd").replace("no-derivatives", "nd"))
    words = set(re.split(r"[\s\-/]+", t))
    if words & {"nc", "nd"}:
        return "nc-nd"
    if "cc0" in words or "public domain" in t:
        return "cc0"
    if "by" in words:
        return "by-sa" if "sa" in words else "by"
    if re.search(r"\b(free standard|standard|editorial)\b", t):
        return "standard"
    return ""


def check_license(meta: dict) -> tuple[bool, bool, str]:
    """(allow import, allow deploy, reason) for a Sketchfab model JSON or an asset meta.

    CC BY / CC BY-SA / CC0: import and deploy. Free Standard / Standard / Editorial: local
    preview only (deploy is blocked). NonCommercial / NoDerivs: refused (decimation and
    compression are a modification). Library / upload / mesh assets without a licence are the
    user's own material."""
    meta = meta or {}
    label, lslug, _ = _license_label(meta)
    if not label.strip() and not lslug:
        if meta.get("source") in ("library", "upload", "mesh"):
            return True, True, "用户自己的素材（素材库 / 上传 / 图生 3D），版权由用户负责"
        return False, False, "没有许可证信息，拒绝导入"
    kind = license_kind(label, lslug)
    if kind == "nc-nd":
        return False, False, f"许可证 {label or lslug} 禁止商用或改作（减面压缩属于改作），拒绝导入"
    if kind == "standard":
        return True, False, f"许可证 {label} 只能本地预览，部署时会被拦截"
    if kind in ("by", "by-sa"):
        return True, True, f"许可证 {label or lslug} 允许改作和部署，需署名"
    if kind == "cc0":
        return True, True, f"许可证 {label or lslug}（公有领域）允许改作和部署"
    return False, False, f"未知许可证 {label or lslug}，拒绝导入"


def _attribution(name: str, author: str, meta: dict) -> tuple[str, str, str]:
    """(attribution text, short licence with version, licence url)."""
    label, lslug, url = _license_label(meta)
    kind = license_kind(label, lslug)
    _, _, short, tmpl = _KINDS.get(kind, (0, 0, "", ""))
    if short:
        m = re.search(r"(\d\.\d)", url or "") or re.search(r"(\d\.\d)", label)
        ver = "1.0" if kind == "cc0" else (m.group(1) if m else "4.0")
        short = f"{short} {ver}"
        url = url or tmpl.format(v=ver)
    else:
        short = label
    url = (url or "").replace("http://", "https://")
    who = f" by {author}" if author else ""
    lic = f", {short}" if short else ""
    return f"{name}{who}{lic}, modified (decimated, compressed)", short, url


# ---------------------------------------------------------------- Sketchfab

def read_token() -> str:
    """Sketchfab API token: settings (data/settings/sketchfab.json "token"), then the
    SKETCHFAB_TOKEN environment variable, then ~/.env. Never logged."""
    try:
        from ..settings import store as settings_store
        p = settings_store.root() / "sketchfab.json"
        if p.is_file():
            tok = str(json.loads(p.read_text()).get("token") or "").strip()
            if tok:
                return tok
    except (OSError, ValueError, ImportError):
        pass
    tok = os.environ.get("SKETCHFAB_TOKEN", "").strip()
    if tok:
        return tok
    env = Path.home() / ".env"
    try:
        for line in env.read_text().splitlines():
            line = line.strip()
            if line.startswith("export "):
                line = line[7:].strip()
            if line.startswith("SKETCHFAB_TOKEN="):
                return line.split("=", 1)[1].strip().strip("'\"")
    except OSError:
        pass
    return ""


def parse_uid(uid_or_url: str) -> str:
    m = UID_RE.search(str(uid_or_url or ""))
    if not m:
        raise AssetError("不是 Sketchfab 模型链接或 uid（需要 32 位十六进制 uid）")
    return m.group(1).lower()


def _http_json(url: str, token: str = "") -> dict:
    headers = {"User-Agent": "evp-site-assets/1"}
    if token:
        headers["Authorization"] = f"Token {token}"
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=60) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        hint = {401: "token 无效", 403: "没有下载权限", 404: "模型不存在或不可下载"}.get(e.code, "")
        raise AssetError(f"Sketchfab 请求失败 HTTP {e.code} {hint}".strip()) from None
    except (urllib.error.URLError, TimeoutError, ValueError) as e:
        raise AssetError(f"Sketchfab 请求失败：{type(e).__name__}") from None


def _download(url: str, dest: Path) -> int:
    """Stream url to dest (pre-signed URL: no token sent)."""
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "evp-site-assets/1"}),
                                    timeout=300) as r, open(dest, "wb") as f:
            shutil.copyfileobj(r, f, 1 << 20)
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise AssetError(f"模型下载失败：{type(e).__name__}") from None
    return dest.stat().st_size


def _new_id(name: str, author: str, key: str) -> str:
    """<slug>-<author>; reused when the same source (key) is imported again."""
    base = "-".join(x for x in (slug(name), slug(author)) if x)[:70].strip("-") or "asset"
    cand = base
    for i in range(2, 100):
        p = root() / cand / "asset.json"
        if not p.exists():
            return cand
        try:
            if json.loads(p.read_text()).get("_key") == key:
                return cand
        except (OSError, ValueError):
            pass
        cand = f"{base[:66]}-{i}"
    raise AssetError("资产 id 冲突太多")


def check_real_size(rs) -> dict | None:
    if rs in (None, {}, ""):
        return None
    if not isinstance(rs, dict) or rs.get("axis") not in SIZE_AXES:
        raise AssetError("real_size_m.axis 只能是 length / width / height / diameter")
    try:
        v = float(rs.get("value"))
    except (TypeError, ValueError):
        v = 0.0
    if not 0 < v <= 10000:
        raise AssetError("real_size_m.value 必须在 (0, 10000] 米之间")
    return {"axis": rs["axis"], "value": v}


def _check_axes(up: str, forward: str) -> tuple[str, str]:
    norm = []
    for s in (up, forward):
        m = re.fullmatch(r"([+-]?)([xyz])", str(s or "").strip().lower())
        if not m:
            raise AssetError(f"轴向 {s!r} 无效，只能是 x / y / z（可带 + / -）")
        norm.append((m.group(1) or "+") + m.group(2))
    if norm[0][1] == norm[1][1]:
        raise AssetError("up 和 forward 必须是两条不同的轴")
    return norm[0].lstrip("+") if norm[0][0] == "+" else norm[0], norm[1]


def import_sketchfab(uid_or_url: str, token: str = "", real_size_m: dict | None = None, log=None, *,
                     budget_tris: int = HERO_TRIS, up: str = "y", forward: str = "+z",
                     optimise: bool = True) -> dict:
    """Licence check (GET /v3/models/<uid>), Download API, raw.glb, asset.json, then optimize().
    Raises AssetError for a refused licence, a model that cannot be downloaded or a bad token."""
    uid = parse_uid(uid_or_url)
    rs = check_real_size(real_size_m)
    up, forward = _check_axes(up, forward)
    m = _http_json(f"{API}/models/{uid}")
    ok, deploy_ok, why = check_license(m)
    if not ok:
        raise AssetError(why)
    if m.get("isDownloadable") is False:
        raise AssetError("作者没有开放下载")
    token = token or read_token()
    if not token:
        raise AssetError("没有 Sketchfab API token（设置、环境变量 SKETCHFAB_TOKEN 或 ~/.env）")
    _say(log, f"Sketchfab {m.get('name')}：{why}")
    dl = _http_json(f"{API}/models/{uid}/download", token)
    glb = dl.get("glb") or {}
    if not glb.get("url"):
        raise AssetError("这个模型没有 GLB 下载（Sketchfab 只提供了 " + ", ".join(sorted(dl)) + "）")
    user = m.get("user") or {}
    name = str(m.get("name") or uid)
    author = str(user.get("username") or user.get("displayName") or "")
    asset_id = _new_id(name, author, f"sketchfab:{uid}")
    d = root() / asset_id
    with _lock(asset_id):
        d.mkdir(parents=True, exist_ok=True)
        part = d / ".raw.glb.part"
        _say(log, f"下载 GLB（约 {round((glb.get('size') or 0) / 1e6, 1)} MB）")
        try:
            size = _download(glb["url"], part)
            _check_glb(part)
        except AssetError:
            part.unlink(missing_ok=True)
            raise
        part.replace(d / "raw.glb")
        text, short, lurl = _attribution(name, author, m)
        rec = {
            "id": asset_id, "name": name, "source": "sketchfab", "uid": uid, "author": author,
            "author_url": str(user.get("profileUrl") or (f"https://sketchfab.com/{author}" if author else "")),
            "url": str(m.get("viewerUrl") or f"https://sketchfab.com/3d-models/{uid}"),
            "license": _license_label(m)[0], "license_short": short, "license_url": lurl,
            "deploy_ok": deploy_ok, "license_note": why, "attribution": text,
            "real_size_m": rs, "up": "y", "forward": "+z", "source_up": up, "source_forward": forward,
            "budget_tris": int(budget_tris),
            "raw": {"file": "raw.glb", "bytes": size, "triangles": int(m.get("faceCount") or 0)},
            "web": None, "bbox_m": None, "parts": [], "thumb": None, "turntable": None,
            "_key": f"sketchfab:{uid}",
        }
        _write(d, rec)
    return optimize(asset_id, budget_tris, log=log) if optimise else rec


def _check_glb(path: Path) -> None:
    from ..assets import store as library  # read-only use of the asset library's validator
    try:
        library.check_glb(Path(path))
    except library.AssetError as e:
        raise AssetError(str(e)) from None


def import_glb(path: Path, meta: dict, log=None) -> dict:
    """A local GLB (asset library, upload, image-to-3D) -> asset (copied to raw.glb), optimised.

    meta: name (required), source (library|upload|mesh, default upload), author, author_url,
    url, license, license_url, real_size_m, up, forward, budget_tris (default 150k; use
    PROP_TRIS for props), id (optional)."""
    path = Path(path)
    meta = dict(meta or {})
    if not path.is_file():
        raise AssetError(f"找不到文件 {path.name}")
    _check_glb(path)
    source = meta.get("source") or "upload"
    if source not in SOURCES or source == "sketchfab":
        raise AssetError("import_glb 的 source 只能是 library / upload / mesh（Sketchfab 用 import_sketchfab）")
    meta["source"] = source
    ok, deploy_ok, why = check_license(meta)
    if not ok:
        raise AssetError(why)
    rs = check_real_size(meta.get("real_size_m"))
    up, forward = _check_axes(meta.get("up") or "y", meta.get("forward") or "+z")
    name = str(meta.get("name") or path.stem)
    author = str(meta.get("author") or "")
    budget = int(meta.get("budget_tris") or HERO_TRIS)
    key = str(meta.get("_key") or f"{source}:{path.resolve()}")
    asset_id = meta.get("id") or _new_id(name, author, key)
    d = _dir(asset_id)
    with _lock(asset_id):
        d.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, d / ".raw.glb.part")
        (d / ".raw.glb.part").replace(d / "raw.glb")
        lic = str(meta.get("license") or "")
        if lic:
            text, short, lurl = _attribution(name, author, {"license": lic, "license_url": meta.get("license_url")})
        else:
            text, short, lurl = (f"{name} by {author}" if author else name), "", ""
        rec = {
            "id": asset_id, "name": name, "source": source, "uid": str(meta.get("uid") or ""),
            "author": author, "author_url": str(meta.get("author_url") or ""), "url": str(meta.get("url") or ""),
            "license": lic, "license_short": short, "license_url": lurl, "deploy_ok": deploy_ok,
            "license_note": why, "attribution": text, "real_size_m": rs, "up": "y", "forward": "+z",
            "source_up": up, "source_forward": forward, "budget_tris": budget,
            "raw": {"file": "raw.glb", "bytes": path.stat().st_size, "triangles": 0},
            "web": None, "bbox_m": None, "parts": [], "thumb": None, "turntable": None, "_key": key,
        }
        _write(d, rec)
    _say(log, f"导入 {name}（{source}）：{why}")
    return optimize(asset_id, budget, log=log)


def import_library(library_id: str, meta: dict | None = None, log=None) -> dict:
    """A model from the asset library (app.assets, read-only) -> site asset."""
    from ..assets import store as library
    rec = library.get(library_id)
    if not rec or rec.get("kind") != "model":
        raise AssetError("素材库里没有这个模型")
    m = {"name": rec.get("name") or library_id, "source": "library", "uid": library_id,
         "_key": f"library:{library_id}", **(meta or {})}
    return import_glb(library.asset_path(library_id), m, log=log)


# ---------------------------------------------------------------- optimise

def _tool(args: list, timeout: int = 900) -> dict:
    if not GLB_TOOL.is_file():
        raise AssetError(f"找不到 {GLB_TOOL}")
    try:
        r = subprocess.run([NODE, str(GLB_TOOL), *[str(a) for a in args]], capture_output=True,
                           text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise AssetError(f"glb_tool {args[0]} 运行失败：{type(e).__name__}") from None
    if r.returncode == 3:
        raise AssetError("缺少 Node 工具包，请先运行 infra/site/setup.sh")
    if r.returncode != 0:
        raise AssetError(f"glb_tool {args[0]} 失败（exit {r.returncode}）：{(r.stderr or r.stdout)[-1200:]}")
    lines = [ln for ln in r.stdout.splitlines() if ln.strip().startswith("{")]
    if not lines:
        raise AssetError(f"glb_tool {args[0]} 没有输出结果")
    return json.loads(lines[-1])


def inspect_glb(path: Path) -> dict:
    """Triangles, bbox, node names ... of any GLB (no changes)."""
    return _tool(["inspect", Path(path)], timeout=300)


def _turntable(preview: Path, bbox: list, d: Path, log=None) -> dict:
    """thumb.jpg + turntable.mp4 via the 3D previs clay turntable (app.previs.assets_build)."""
    try:
        from ..previs import assets_build
        with tempfile.TemporaryDirectory(prefix="evp-site-tt-") as td:
            meta = Path(td) / "meta.json"
            meta.write_text(json.dumps({"bbox": {"min": bbox[0], "max": bbox[1]}, "rig": None}))
            out = Path(td) / "tt"
            files = assets_build.turntable(preview, meta, out)
            res = {}
            for name, p in files.items():
                if Path(p).is_file():
                    shutil.copyfile(p, d / name)
                    res[name] = name
            return res
    except Exception as e:  # noqa: BLE001 - a failed preview does not lose the asset
        _say(log, f"转台预览失败：{type(e).__name__}: {str(e)[:300]}")
        return {}


def optimize(asset_id: str, budget_tris: int | None = None, log=None, *, turntable: bool = True) -> dict:
    """raw.glb -> web.glb (normalised, real size, simplified to budget_tris, meshopt, WebP
    textures), parts, bbox, thumb.jpg + turntable.mp4; updates and returns asset.json."""
    d = _dir(asset_id)
    with _lock(asset_id):
        rec = load_asset(asset_id)
        budget = int(budget_tris or rec.get("budget_tris") or HERO_TRIS)
        if budget < 100:
            raise AssetError("三角形预算至少 100")
        raw = d / (rec.get("raw") or {}).get("file", "raw.glb")
        if not raw.is_file():
            raise AssetError("raw.glb 不存在")
        opts = {"budget_tris": budget, "max_texture": MAX_TEXTURE, "real_size_m": rec.get("real_size_m"),
                "up": rec.get("source_up") or "y", "forward": rec.get("source_forward") or "+z"}
        _say(log, f"优化 {asset_id}：预算 {budget} 三角形")
        with tempfile.TemporaryDirectory(prefix="evp-site-opt-", dir=d) as td:
            web, prev = Path(td) / "web.glb", Path(td) / "preview.glb"
            res = _tool(["optimize", raw, web, prev, json.dumps(opts)])
            web.replace(d / "web.glb")
            tt = _turntable(prev, res["bbox_m"], d, log) if turntable else {}
        rec = load_asset(asset_id)  # re-read: keep anything written meanwhile
        rec["budget_tris"] = budget
        rec["raw"] = {"file": raw.name, "bytes": raw.stat().st_size, "triangles": res["raw_triangles"]}
        rec["web"] = {"file": "web.glb", "bytes": (d / "web.glb").stat().st_size,
                      "triangles": res["web_triangles"], "textures": res["textures"],
                      "draco": False, "meshopt": True, "max_texture": MAX_TEXTURE}
        rec["scale"] = res["scale"]
        rec["bbox_m"] = res["bbox_m"]
        rec["parts"] = res["parts"]
        if not rec.get("real_size_m"):
            rec["size_note"] = "没有真实尺寸，保持模型原尺寸（按 1 单位 = 1 米）"
        else:
            rec.pop("size_note", None)
        if turntable:
            rec["thumb"] = tt.get("thumb.jpg")
            rec["turntable"] = tt.get("turntable.mp4")
        _write(d, rec)
    w = rec["web"]
    _say(log, f"{asset_id}：{rec['raw']['triangles']} → {w['triangles']} 三角形，"
              f"{rec['raw']['bytes'] // 1024} KB → {w['bytes'] // 1024} KB，{len(rec['parts'])} 个部件")
    return rec


def set_real_size(asset_id: str, real_size_m: dict, log=None) -> dict:
    """Record a researched / user real size and rebuild web.glb at that size."""
    rs = check_real_size(real_size_m)
    with _lock(asset_id):
        rec = load_asset(asset_id)
        rec["real_size_m"] = rs
        _write(_dir(asset_id), rec)
    return optimize(asset_id, log=log)


def public(rec: dict) -> dict:
    """asset.json without internal keys (for plan prompts and the API)."""
    return {k: v for k, v in rec.items() if not k.startswith("_")}
