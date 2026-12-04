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
            if meta.get("owner_confirmed"):
                return True, True, "用户已确认拥有这个模型的版权，可以部署"
            return True, False, "用户自己的素材（素材库 / 上传 / 图生 3D）：确认拥有版权后才能部署"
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
            "owner_confirmed": bool(meta.get("owner_confirmed")) if not lic else None,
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


def optimize(asset_id: str, budget_tris: int | None = None, log=None, *, turntable: bool = False,
             thumb: bool = True) -> dict:
    """raw.glb -> web.glb (normalised, real size, simplified to budget_tris, meshopt, WebP
    textures), parts, bbox, a textured thumb.jpg (site runtime render; thumb=False skips it)
    and optionally the clay turntable.mp4 (turntable=True); updates and returns asset.json."""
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
            (d / "web.unsplit.glb").unlink(missing_ok=True)  # stale: split again below
            tt = _turntable(prev, res["bbox_m"], d, log) if turntable else {}
        rec = load_asset(asset_id)  # re-read: keep anything written meanwhile
        rec["budget_tris"] = budget
        rec["raw"] = {"file": raw.name, "bytes": raw.stat().st_size, "triangles": res["raw_triangles"]}
        rec["web"] = {"file": "web.glb", "bytes": (d / "web.glb").stat().st_size,
                      "triangles": res["web_triangles"], "textures": res["textures"],
                      "draco": False, "meshopt": True, "max_texture": MAX_TEXTURE}
        # vision-labelled parts survive a rebuild; a new real size rescales them (web.glb is
        # normalised around the base centre, so positions scale about the origin)
        old_scale = rec.get("parts_scale") or rec.get("scale") or res["scale"]
        k = (res["scale"] / old_scale) if old_scale else 1.0
        vision = []
        for p in rec.get("parts") or []:
            if p.get("source") == "vision":
                vision.append(dict(p, center_m=[round(x * k, 3) for x in p["center_m"]],
                                   bbox_m=[[round(x * k, 3) for x in c] for c in p["bbox_m"]]))
        rec["scale"] = res["scale"]
        rec["bbox_m"] = res["bbox_m"]
        rec["parts"] = vision + [dict(p, source="node") for p in res["parts"]]
        if vision:
            rec["parts_scale"] = res["scale"]
        if not rec.get("real_size_m"):
            rec["size_note"] = "没有真实尺寸，保持模型原尺寸（按 1 单位 = 1 米）"
        else:
            rec.pop("size_note", None)
        if turntable:
            rec["turntable"] = tt.get("turntable.mp4")
            if not rec.get("thumb"):
                rec["thumb"] = tt.get("thumb.jpg")
        _write(d, rec)
    if rec.get("movable_specs"):  # the rebuilt web.glb has no movable nodes yet
        try:
            rec = split_movable(asset_id, rec["movable_specs"], log=log, reject=rec.get("movable_reject") or ())
        except AssetError as e:
            _say(log, f"可动部件重新拆分失败：{str(e)[:200]}")
            with _lock(asset_id):
                rec = load_asset(asset_id)
                rec["movable"] = []
                _write(d, rec)
    if thumb:
        try:  # textured thumbnail through the site runtime (replaces the clay frame)
            rec = make_thumb(asset_id, log=log)
        except Exception as e:  # noqa: BLE001 - a missing thumbnail never loses the asset
            _say(log, f"缩略图失败：{type(e).__name__}: {str(e)[:200]}")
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


# ---------------------------------------------------------------- owner confirmation

def needs_owner(rec: dict) -> bool:
    """A library / upload / image-to-3D asset without a licence is the user's own material:
    it may be previewed, but deployed only after the user confirms they own it."""
    return rec.get("source") in ("library", "upload", "mesh") and not str(rec.get("license") or "").strip()


def confirm_owner(asset_id: str, confirmed: bool = True) -> dict:
    """Record the user's ownership confirmation (asset.json owner_confirmed) and set deploy_ok
    from it. Only for assets without a licence (needs_owner); others raise AssetError."""
    with _lock(asset_id):
        rec = load_asset(asset_id)
        if not needs_owner(rec):
            raise AssetError("这个模型有许可证，部署权限由许可证决定，不需要确认版权")
        rec["owner_confirmed"] = bool(confirmed)
        rec["deploy_ok"] = bool(confirmed)
        rec["license_note"] = ("用户已确认拥有这个模型的版权，可以部署" if confirmed
                               else "用户自己的素材：确认拥有版权后才能部署")
        _write(_dir(asset_id), rec)
    return rec


# ---------------------------------------------------------------- real size from research

SIZE_SYSTEM = """You match researched facts to 3D models. For each model, decide whether ONE of
the facts explicitly states that same object's overall length, width, height or diameter in
metres (or in a unit you can convert exactly). Only use a fact that names the object (any of
its designations) and gives the number; never estimate, never combine facts.
Return ONLY JSON: {"sizes": [{"asset": "<asset id>", "axis": "length|width|height|diameter",
"value": <metres>, "fact": "<fact id>", "quote": "<the number as written in the fact>"}]}
Leave a model out when no fact gives its size."""


def sizes_from_facts(assets: list[dict], facts: dict, log=None, *, ask=None) -> list[dict]:
    """One Opus call: [{asset, axis, value, fact}] for the assets whose size a research fact
    states. Every answer is checked: the fact id exists and its claim contains the quoted
    number. Returns [] when there are no assets or no facts."""
    rows = [f for f in (facts or {}).get("facts") or [] if isinstance(f, dict) and f.get("id")]
    assets = [a for a in assets or [] if a.get("id")]
    if not rows or not assets:
        return []
    if ask is None:
        from .. import llm
        ask = llm.ask
    models = []
    for a in assets:
        bb = a.get("bbox_m") or [[0, 0, 0], [0, 0, 0]]
        models.append({"asset": a["id"], "name": a.get("name"),
                       "current_size_m": {"width_x": round(bb[1][0] - bb[0][0], 2),
                                          "height_y": round(bb[1][1] - bb[0][1], 2),
                                          "length_z": round(bb[1][2] - bb[0][2], 2)}})
    user = ("Models:\n" + json.dumps(models, ensure_ascii=False) + "\n\nFacts:\n"
            + "\n".join(f"{f['id']}: {f.get('claim')}" for f in rows[:80]))
    try:
        from ..canvas.design import json_obj
        obj = json_obj(ask(SIZE_SYSTEM, user, max_tokens=2000))
    except Exception as e:  # noqa: BLE001 - sizing is best effort
        _say(log, f"尺寸匹配失败：{str(e)[:200]}")
        return []
    claims = {str(f["id"]): str(f.get("claim") or "") for f in rows}
    ids = {a["id"] for a in assets}
    out = []
    for it in obj.get("sizes") or []:
        if not isinstance(it, dict) or it.get("asset") not in ids or it.get("axis") not in SIZE_AXES:
            continue
        claim = claims.get(str(it.get("fact")))
        quote = str(it.get("quote") or "").strip()
        try:
            v = float(it.get("value"))
        except (TypeError, ValueError):
            continue
        if not claim or not quote or quote not in claim or not 0.05 < v < 10000:
            continue
        out.append({"asset": it["asset"], "axis": it["axis"], "value": round(v, 3), "fact": str(it["fact"])})
    return out


def _axis_len(rec: dict, axis: str) -> float:
    bb = rec.get("bbox_m") or [[0, 0, 0], [0, 0, 0]]
    sx, sy, sz = (bb[1][i] - bb[0][i] for i in range(3))
    return {"length": sz, "width": sx, "height": sy, "diameter": max(sx, sz)}[axis]


def apply_sizes(sizes: list[dict], log=None, tolerance: float = 0.02) -> list[dict]:
    """set_real_size for each researched size that differs from the model's current size by
    more than tolerance. Returns [{asset, axis, value, fact, before, applied}]."""
    out = []
    for s in sizes or []:
        rec = load_asset(s["asset"])
        before = round(_axis_len(rec, s["axis"]), 3)
        applied = before <= 0 or abs(before - s["value"]) / max(before, 1e-6) > tolerance
        if applied:
            set_real_size(s["asset"], {"axis": s["axis"], "value": s["value"]}, log=log)
        with _lock(s["asset"]):
            rec = load_asset(s["asset"])
            rec["real_size_m"] = {"axis": s["axis"], "value": s["value"]}
            rec["real_size_fact"] = s["fact"]
            rec.pop("size_note", None)
            _write(_dir(s["asset"]), rec)
        out.append(dict(s, before=before, applied=applied))
        _say(log, f"{s['asset']}：{s['axis']} {before} → {s['value']} 米（事实 {s['fact']}）"
                  + ("" if applied else "，差别很小，不重建"))
    return out


# ---------------------------------------------------------------- textured stills, part labels

VIEWS = (  # name, direction from the model centre to the camera (world: +y up, +z forward)
    ("front", (0.0, 0.18, 1.0)), ("back", (0.0, 0.18, -1.0)), ("left", (1.0, 0.18, 0.0)),
    ("right", (-1.0, 0.18, 0.0)), ("top", (0.0, 1.0, 0.12)), ("three-quarter", (0.75, 0.45, 0.85)),
)
STILL_W, STILL_H = 1024, 768
FOV = 30.0
BARE_SECTION = """export default {
  id: "view",
  setup(ctx) {
    for (const id of ["copy", "dots", "foot", "progress", "kicker", "vignette", "grain", "scrim"]) {
      const el = document.getElementById(id);
      if (el) el.style.display = "none";
    }
  },
  update(ctx, p) {},
};
"""
LABEL_SYSTEM = """You label the visible components of a 3D model from textured renders.
The model sits in a world box: x from x0 to x1, y (up) from y0 to y1, z (the model's front
direction) from z0 to z1. Each image says which world axis points to the RIGHT and UP on
screen. Name the obvious functional or visual components of whatever this object is (for
example the main structural pieces, moving parts, openings, appendages, sensors, wheels or
legs) -- 6 to 14 regions, only things you can actually see.
For each give its box as FRACTIONS of the world box (0 = the min side, 1 = the max side) on
each axis. Return ONLY JSON:
{"object": "what the object is, a few words",
 "parts": [{"name": "short-english-slug", "label": "short name in the site's language",
            "x": [f0, f1], "y": [f0, f1], "z": [f0, f1]}]}"""


def _screen_axes(direction) -> tuple[str, str]:
    """Which world axis is screen-right and screen-up for a camera looking from `direction`."""
    import numpy as np
    f = -np.asarray(direction, float)
    f /= np.linalg.norm(f)
    up = np.array([0.0, 1.0, 0.0])
    r = np.cross(f, up)
    r /= np.linalg.norm(r)
    u = np.cross(r, f)

    def name(v):
        i = int(np.argmax(np.abs(v)))
        return ("+" if v[i] > 0 else "-") + "xyz"[i]
    return name(r), name(u)


def _view_plan(rec: dict, views=VIEWS) -> dict:
    import math
    bb = rec.get("bbox_m") or [[-0.5, 0, -0.5], [0.5, 1, 0.5]]
    c = [(bb[0][i] + bb[1][i]) / 2 for i in range(3)]
    r = max(0.1, math.dist(bb[0], bb[1]) / 2)
    dist = r / math.sin(math.radians(FOV / 2)) * 0.78   # bounding sphere is loose (antennas, thin parts)
    secs = []
    for name, d in views:
        n = math.sqrt(sum(x * x for x in d))
        pos = [round(c[i] + d[i] / n * dist, 3) for i in range(3)]
        key = {"pos": pos, "target": [round(x, 3) for x in c], "fov": FOV}
        secs.append({"id": name, "kind": "feature", "heading": "", "body": "", "assets": [rec["id"]],
                     "mood": "view", "camera": {"keys": [dict(key, p=0.0), dict(key, p=1.0)], "ease": "linear"}})
    return {"title": rec.get("name") or rec["id"], "language": "zh",
            "scene": {"world": "studio", "scale_m": max(4.0, round(r * 4, 1)), "procedural": []},
            "sections": secs}


VIEW_THEME = {"palette": {"bg": "#c9ccd1", "ink": "#111111", "dim": "#555555", "accent": "#e0603f",
                          "accent2": "#3a7ca5"},
              "moods": {"view": {"light": "studio", "env": {"kind": "room", "intensity": 0.9},
                                 "fog": None, "ground": {"kind": "shadow", "opacity": 0.3}, "sky": "bg"}},
              "mood_default": "view", "post": {"bloom": 0, "dof": None, "grain": 0, "vignette": 0},
              "layout": "left"}


def render_views(asset_id: str, out_dir: Path, views=VIEWS, w: int = STILL_W, h: int = STILL_H):
    """Textured stills of web.glb through the site runtime (page.build_page + render_stills,
    software WebGL). Returns [(view name, png path, (screen-right axis, screen-up axis))]."""
    from . import page
    rec = load_asset(asset_id)
    if not (rec.get("web") or {}).get("file"):
        raise AssetError("还没有 web.glb，先优化模型")
    plan = _view_plan(rec, views)
    out_dir = Path(out_dir)
    site = out_dir / "site"
    shutil.rmtree(site, ignore_errors=True)
    page.build_page(site, plan, VIEW_THEME, {s["id"]: BARE_SECTION for s in plan["sections"]},
                    [dict(rec, _dir=str(_dir(asset_id)))])
    paths, rows = page.render_stills(site, [(s["id"], 0.5) for s in plan["sections"]], out_dir, w=w, h=h)
    errs = [e for r in rows for e in r.get("errors") or []]
    if errs:
        raise AssetError("渲染出错：" + "; ".join(errs)[:300])
    return [(name, p, _screen_axes(d)) for (name, d), p in zip(views, paths)]


def make_thumb(asset_id: str, log=None) -> dict:
    """thumb.jpg: one textured 3/4 view (replaces the clay turntable frame)."""
    from PIL import Image
    d = _dir(asset_id)
    with tempfile.TemporaryDirectory(prefix="evp-site-thumb-", dir=d) as td:
        [(_, png, _)] = render_views(asset_id, Path(td), views=[VIEWS[-1]], w=960, h=640)
        with Image.open(png) as im:
            im.convert("RGB").resize((720, 480), Image.LANCZOS).save(d / "thumb.jpg", "JPEG", quality=86)
    with _lock(asset_id):
        rec = load_asset(asset_id)
        rec["thumb"] = "thumb.jpg"
        rec["thumb_kind"] = "textured"
        _write(d, rec)
    _say(log, f"{asset_id}：带贴图的缩略图")
    return rec


def _frac(v) -> tuple[float, float] | None:
    try:
        a, b = sorted(float(x) for x in v)
    except (TypeError, ValueError):
        return None
    a, b = max(0.0, min(1.0, a)), max(0.0, min(1.0, b))
    return (a, b) if b - a >= 0.01 else None


def parse_labels(text: str, rec: dict) -> tuple[str, list[dict]]:
    """Vision answer -> (object description, parts [{name, label, center_m, bbox_m, source}])."""
    from ..canvas.design import json_obj
    obj = json_obj(text)
    lo, hi = (rec.get("bbox_m") or [[0, 0, 0], [1, 1, 1]])
    parts, seen = [], set()
    for it in obj.get("parts") or []:
        if not isinstance(it, dict):
            continue
        name = slug(it.get("name") or "")[:40]
        fr = [_frac(it.get(k)) for k in "xyz"]
        if not name or name in seen or any(f is None for f in fr):
            continue
        seen.add(name)
        b0 = [round(lo[i] + (hi[i] - lo[i]) * fr[i][0], 3) for i in range(3)]
        b1 = [round(lo[i] + (hi[i] - lo[i]) * fr[i][1], 3) for i in range(3)]
        parts.append({"name": name, "label": str(it.get("label") or name)[:24],
                      "center_m": [round((b0[i] + b1[i]) / 2, 3) for i in range(3)],
                      "bbox_m": [b0, b1], "source": "vision"})
    return str(obj.get("object") or "")[:120], parts[:14]


def label_parts(asset_id: str, log=None, *, ask_images=None, force: bool = False,
                language: str = "中文") -> dict:
    """Named regions from ONE Opus vision call on textured stills from 6 angles (rendered
    through the site runtime). Merged into asset.json parts (source "vision", listed first; the
    node-derived parts stay after them); also writes a textured thumb.jpg. Skipped when the
    asset already has vision parts (force=True relabels)."""
    rec = load_asset(asset_id)
    if not force and any(p.get("source") == "vision" for p in rec.get("parts") or []):
        return rec
    if ask_images is None:
        from .. import llm
        ask_images = llm.ask_images
    d = _dir(asset_id)
    lo, hi = rec["bbox_m"]
    with tempfile.TemporaryDirectory(prefix="evp-site-label-", dir=d) as td:
        shots = render_views(asset_id, Path(td))
        user = (f"World box (metres): x0={lo[0]:.2f} x1={hi[0]:.2f}, y0={lo[1]:.2f} y1={hi[1]:.2f}, "
                f"z0={lo[2]:.2f} z1={hi[2]:.2f}. Labels in {language}.\n"
                + "\n".join(f"image {i + 1}: {n} view; screen right = {r}, screen up = {u}"
                            for i, (n, _, (r, u)) in enumerate(shots)))
        text = ask_images(LABEL_SYSTEM, user, [Path(p).read_bytes() for _, p, _ in shots],
                          max_tokens=3000)
        what, parts = parse_labels(text, rec)
        from PIL import Image
        with Image.open(shots[-1][1]) as im:  # the 3/4 view doubles as the textured thumbnail
            im.convert("RGB").resize((720, 540), Image.LANCZOS).save(d / "thumb.jpg", "JPEG", quality=86)
    if not parts:
        raise AssetError("视觉标注没有返回可用的部件")
    with _lock(asset_id):
        rec = load_asset(asset_id)
        node_parts = [p for p in rec.get("parts") or [] if p.get("source") != "vision"]
        for p in node_parts:
            p.setdefault("source", "node")
        rec["parts"] = parts + node_parts
        rec["object"] = what
        rec["parts_scale"] = rec.get("scale")
        rec["thumb"], rec["thumb_kind"] = "thumb.jpg", "textured"
        _write(d, rec)
    _say(log, f"{asset_id}：视觉标注 {len(parts)} 个部件（{what}）")
    return rec


# ---------------------------------------------------------------- movable parts

MOVABLE_KINDS = ("spin", "yaw", "pitch", "roll")
ROUGH_CROSSING = 0.15    # share of a part's triangles that cross its region boundary
MIN_PART_TRIS = 8
_SPIN_WORDS = {"rotor", "rotors", "propeller", "propellers", "prop", "props", "fan", "fans", "blade", "blades",
               "wheel", "wheels", "tire", "tires", "tyre", "tyres", "axle", "rim", "rims", "impeller", "turbine"}
_YAW_WORDS = {"turret", "cupola", "turntable", "head"}
_PITCH_WORDS = {"gun", "guns", "barrel", "barrels", "cannon", "howitzer", "autocannon"}
_NEVER = {"track", "tracks", "tread", "treads", "skirt", "skirts", "rack", "basket", "bin", "box", "launcher",
          "launchers", "gear", "door", "hatch", "deck", "grille", "drum", "drums", "antenna", "body", "hull",
          "fuselage", "chassis", "frame"}


def _ext(b):
    return [b[1][i] - b[0][i] for i in range(3)]


def _vol(b):
    e = _ext(b)
    return max(0.0, e[0]) * max(0.0, e[1]) * max(0.0, e[2])


def _overlap(a, b) -> float:
    return _vol([[max(a[0][i], b[0][i]) for i in range(3)], [min(a[1][i], b[1][i]) for i in range(3)]]) \
        if all(min(a[1][i], b[1][i]) > max(a[0][i], b[0][i]) for i in range(3)) else 0.0


def _rotor_like(b, model) -> bool:
    """A flat thin disc high up spanning much of the model (seen from above)."""
    e, m = _ext(b), _ext(model)
    span = max(e[0], e[2])
    return (span > 0 and e[1] <= 0.12 * span and b[0][1] >= model[0][1] + 0.7 * m[1]
            and span >= 0.5 * max(m[0], m[2]))


def _long_thin(b) -> bool:
    e = _ext(b)
    L = max(e[0], e[2])
    return L > 0 and L >= 2.5 * min(e[0], e[2]) and L >= 2.5 * e[1]


def classify_part(part: dict, model_bbox) -> str | None:
    """spin | yaw | pitch | None for one vision part, from its name and its box (generic)."""
    words = set(re.split(r"[^a-z0-9]+", str(part.get("name") or "").lower())) - {""}
    b = part["bbox_m"]
    if words & _NEVER and not words & _SPIN_WORDS:
        return None
    if words & _SPIN_WORDS:
        return "spin"
    if words & _PITCH_WORDS and _long_thin(b):
        return "pitch"
    if words & _YAW_WORDS:
        return "yaw"
    if _rotor_like(b, model_bbox):
        return "spin"
    return None


def _shrink(b, k=0.04):
    e = _ext(b)
    return [[b[0][i] + e[i] * k for i in range(3)], [b[1][i] - e[i] * k for i in range(3)]]


def _region(spec: dict, model_bbox) -> dict:
    """The selection region (glb_tool split) for one spec with a bbox_m."""
    b, kind = spec["bbox_m"], spec["kind"]
    e = _ext(b)
    c = [(b[0][i] + b[1][i]) / 2 for i in range(3)]
    r = {"name": spec["name"], "kind": kind, "parent": spec.get("parent"),
         "outer": [list(b[0]), list(b[1])]}   # crossing is measured against the full box
    if kind != "spin":
        lo, hi = _shrink(b)
        if kind == "yaw":   # a block sitting on something: raise the floor a bit more
            lo[1] = b[0][1] + 0.08 * e[1]
            top = spec.get("_body_top")
            if top is not None and b[0][1] < top < b[0][1] + 0.6 * e[1]:
                # the box reaches down into the body it sits on: start at the body's top
                lo[1] = max(lo[1], top + 0.02 * e[1])
        r.update(min=lo, max=hi)
        return r
    thin = e.index(min(e))
    others = [i for i in range(3) if i != thin]
    if _rotor_like(b, model_bbox) or e[thin] <= 0.5 * min(e[o] for o in others):
        # rotor / propeller / fan: a disc about its thinnest extent; for a rotor over a body the
        # bottom of the box is the top of that body, so only a band above it is taken
        lo, hi = [list(x) for x in b]
        lo[thin] = b[0][thin] + 0.15 * e[thin]
        hi[thin] = b[1][thin] + 0.05 * e[thin]
        # the vision box is approximate: blade tips may poke out of it
        r.update(min=lo, max=hi, cyl={"axis": thin, "c": [c[i] for i in others],
                                       "r": max(e[i] for i in others) / 2 * 1.08})
        for i in others:
            lo[i], hi[i] = lo[i] - 0.08 * e[i], hi[i] + 0.08 * e[i]
            r["outer"][0][i], r["outer"][1][i] = lo[i], hi[i]
        return r
    # wheel-like: the horizontal axis whose extent differs most from the other two
    ax = max((0, 2), key=lambda i: abs(e[i] - sum(e[j] for j in range(3) if j != i) / 2))
    oth = [i for i in range(3) if i != ax]
    d = sum(e[i] for i in oth) / 2
    lo, hi = [list(x) for x in b]
    r["cyl"] = {"axis": ax, "c": [c[i] for i in oth], "r": d / 2 * 0.98}
    if ax == 0 and e[0] > 1.2 * d and abs(c[0]) < 0.1 * e[0]:
        # one box over the wheels of both sides: only the outer bands, mirrored in x
        lo[0], hi[0] = b[1][0] - 0.45 * d, b[1][0] + 0.02 * d
        r["mirror_x"] = True
    r.update(min=lo, max=hi)
    return r


def movable_specs(rec: dict) -> list[dict]:
    """Movable candidates [{name, kind, parent, bbox_m}] from the vision parts (generic rules:
    rotor-like flat discs and wheels spin, a turret yaws, a long thin gun pitches and rides on the
    yaw part it touches; a candidate mostly inside another of the same kind is part of it)."""
    model = rec.get("bbox_m") or [[0, 0, 0], [1, 1, 1]]
    vis = [p for p in rec.get("parts") or [] if p.get("source") == "vision" and p.get("bbox_m")]
    cands = []
    for p in vis:
        k = classify_part(p, model)
        if k:
            cands.append({"name": p["name"], "kind": k, "parent": None, "bbox_m": p["bbox_m"]})
    out = []
    for c in cands:  # drop attachments that sit inside a larger part of the same kind
        inside = any(o is not c and o["kind"] == c["kind"] and _vol(o["bbox_m"]) > _vol(c["bbox_m"])
                     and _overlap(o["bbox_m"], c["bbox_m"]) > 0.6 * _vol(c["bbox_m"]) for o in cands)
        if not inside:
            out.append(c)
    yaws = [c for c in out if c["kind"] == "yaw"]
    for c in out:
        if c["kind"] != "pitch":
            continue
        g = 0.2 * max(_ext(c["bbox_m"]))   # a gun's rear end sits in or next to its mount
        grow = [[v - g for v in c["bbox_m"][0]], [v + g for v in c["bbox_m"][1]]]
        touch = [y for y in yaws if _overlap(grow, y["bbox_m"]) > 0]
        if touch:
            c["parent"] = max(touch, key=lambda y: _overlap(grow, y["bbox_m"]))["name"]
    return out


def _order(specs: list[dict]) -> list[dict]:
    """Children before parents, then smaller before larger (first matching region wins)."""
    depth = {}

    def dep(s, seen=()):
        if s["name"] in depth:
            return depth[s["name"]]
        p = next((o for o in specs if o["name"] == s.get("parent") and o["name"] not in seen), None)
        depth[s["name"]] = 0 if p is None else dep(p, (*seen, s["name"])) + 1
        return depth[s["name"]]
    return sorted(specs, key=lambda s: (-dep(s), _vol(s["bbox_m"])))


def _check_specs(specs, rec) -> list[dict]:
    by = {p["name"]: p for p in rec.get("parts") or [] if p.get("bbox_m")}
    out = []
    for s in specs:
        if not isinstance(s, dict) or s.get("kind") not in MOVABLE_KINDS:
            raise AssetError(f"可动部件 {s!r}：kind 只能是 {' / '.join(MOVABLE_KINDS)}")
        name = slug(s.get("name") or "")
        bb = s.get("bbox_m") or (by.get(s.get("name")) or {}).get("bbox_m")
        if not name or not bb:
            raise AssetError(f"可动部件 {s.get('name')!r}：没有这个部件，也没有给 bbox_m")
        out.append({"name": name, "kind": s["kind"], "parent": slug(s["parent"]) if s.get("parent") else None,
                    "bbox_m": bb,
                    "_own_box": bool(s.get("bbox_m")) and s["bbox_m"] != (by.get(s.get("name")) or {}).get("bbox_m"),
                    **({"quality": s["quality"]} if s.get("quality") else {})})
    names = {s["name"] for s in out}
    vis = [p for p in rec.get("parts") or [] if p.get("source") == "vision" and p.get("bbox_m")]
    for s in out:
        if s["parent"] not in names:
            s["parent"] = None
        if s["kind"] == "yaw":  # the body it sits on: the largest other part under it
            under = [p for p in vis if p["name"] != s["name"] and p["name"] not in names
                     and _overlap(p["bbox_m"], s["bbox_m"]) > 0 and p["bbox_m"][0][1] < s["bbox_m"][0][1]]
            if under:
                s["_body_top"] = max(under, key=lambda p: _vol(p["bbox_m"]))["bbox_m"][1][1]
    return out


def split_movable(asset_id: str, specs: list[dict] | None = None, log=None, *,
                  reject=()) -> dict:
    """Split movable parts out of web.glb into nodes mv_<name> (origin = pivot) and write
    asset.json `movable`. specs [{name, kind, parent?, bbox_m?, quality?}] (bbox_m defaults to the
    part of that name); None derives them from the vision parts (movable_specs). A split whose
    triangles cross the region boundary too often (> 15 %) or that takes almost nothing is rated
    rough; rough parts and the names in `reject` (or specs with quality "rough", e.g. after a
    visual check) are not split and not listed. The original stays as web.unsplit.glb; running
    it again starts from that file. Returns asset.json."""
    d = _dir(asset_id)
    rec = load_asset(asset_id)
    if not (rec.get("web") or {}).get("file"):
        raise AssetError("还没有 web.glb，先优化模型")
    specs = _check_specs(movable_specs(rec) if specs is None else specs, rec)
    model = rec.get("bbox_m")
    rejected = {slug(x) for x in reject} | {s["name"] for s in specs if s.get("quality") == "rough"}
    unsplit = d / "web.unsplit.glb"
    with _lock(asset_id):
        if not unsplit.is_file():
            shutil.copyfile(d / "web.glb", unsplit)
        report: dict[str, dict] = {}
        live = [s for s in specs if s["name"] not in rejected]
        res = {"parts": []}
        with tempfile.TemporaryDirectory(prefix="evp-site-split-", dir=d) as td:
            out = Path(td) / "web.glb"
            for _ in range(3):  # split, drop rough parts, split again without them
                names = {s["name"] for s in live}
                for s in live:
                    if s["parent"] not in names:
                        s["parent"] = None
                regions = [_region(s, model) for s in _order(live)]
                res = _tool(["split", unsplit, out, json.dumps(regions)]) if regions else {"parts": []}
                rough = set()
                for p in res["parts"]:
                    q = "ok" if p["triangles"] >= MIN_PART_TRIS and p["crossing_ratio"] <= ROUGH_CROSSING else "rough"
                    report[p["name"]] = dict(p, quality=q)
                    if q == "rough":
                        rough.add(p["name"])
                if not rough:
                    break
                live = [s for s in live if s["name"] not in rough]
            if live:
                out.replace(d / "web.glb")
            else:
                shutil.copyfile(unsplit, d / "web.glb")
        rec = load_asset(asset_id)
        kinds = {s["name"]: s for s in specs}
        movable, skipped = [], []
        for s in specs:
            p = report.get(s["name"]) or {}
            if s["name"] in {x["name"] for x in live} and p.get("node"):
                movable.append({"name": s["name"], "node": p["node"], "kind": s["kind"],
                                "axis": p["axis"], "pivot_m": p["pivot_m"], "parent": p.get("parent"),
                                "triangles": p["triangles"], "quality": "ok"})
            else:
                why = "visual" if s["name"] in rejected else (
                    "empty" if not p.get("triangles") else f"crossing {p.get('crossing_ratio')}")
                skipped.append({"name": s["name"], "kind": kinds[s["name"]]["kind"], "quality": "rough",
                                "triangles": p.get("triangles", 0), "reason": why})
        rec["movable"] = movable
        rec["movable_rough"] = skipped
        # kept for rebuilds (optimize re-splits); a part's box is re-read then (it may be rescaled)
        rec["movable_specs"] = [{k: v for k, v in s.items() if not k.startswith("_")
                                 and (k != "bbox_m" or s["_own_box"])} for s in specs]
        rec["movable_reject"] = sorted(rejected)
        rec["web"] = dict(rec["web"], bytes=(d / "web.glb").stat().st_size, unsplit="web.unsplit.glb")
        _write(d, rec)
    _say(log, f"{asset_id}：可动部件 {[m['name'] for m in movable]}"
              + (f"，粗糙未拆 {[s['name'] for s in skipped]}" if skipped else ""))
    return rec
