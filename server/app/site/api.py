"""HTTP routes of the website generator (docs/SITE_CONTRACT.md §9).

/api/sites                       GET list, POST create
/api/sites/presets               GET style presets (site/presets/*.json)
/api/sites/assets                GET site assets (data/sites/_assets/*/asset.json)
/api/sites/assets/library        GET library models; POST import one   (app.assets, read only)
/api/sites/assets/sketchfab/info GET license + metadata of a Sketchfab model before importing
/api/sites/assets/sketchfab      POST import a Sketchfab model (token: settings -> env -> ~/.env)
/api/sites/assets/upload         POST multipart GLB
/api/sites/assets/{aid}[/thumb]  GET one asset / its thumbnail
/api/sites/{id}                  GET, DELETE
/api/sites/{id}/sample-review    POST approve | revise
/api/sites/{id}/files[/{path}]   GET index / read-only job files
/api/sites/{id}/deploy           POST {confirm: true}  (S3 + CloudFront, refused on license)
/api/sites/{id}/record           POST {seconds, to_library}
/sites/{id}/{path}               GET static preview, read only from dist/

main.py includes `router` at integration (optional module "site"); the startup hook below
marks site jobs a dead process left running as failed.
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
import traceback
import urllib.request
import uuid
from pathlib import Path
from typing import Literal, Optional

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.routing import APIRoute
from pydantic import BaseModel, Field

from . import pipeline as P

router = APIRouter(prefix="/api/sites")
ASSET_ID = re.compile(r"[a-z0-9][a-z0-9_-]{0,95}")
SKETCHFAB_UID = re.compile(r"(?:^|[-/])([0-9a-f]{32})(?:$|[/?#])")
SKETCHFAB_API = "https://api.sketchfab.com/v3/models/"
MAX_UPLOAD = 200 * 1024 * 1024
# job files readable through /files/{path}: top-level names and the extensions served
FILE_TOPS = {"research", "design", "sections", "review", "eval", "stills", "plan.json",
             "plan_problems.json", "theme.json", "pipeline.log", "record.mp4", "deploy.json",
             "record_errors.json"}
FILE_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp",
              ".json": "application/json", ".js": "text/plain", ".md": "text/markdown",
              ".log": "text/plain", ".txt": "text/plain", ".mp4": "video/mp4", ".html": "text/plain"}


@router.on_event("startup")
def _recover() -> None:
    P.recover()


def _sid(site_id: str) -> str:
    if not P.valid_id(site_id):
        raise HTTPException(404, "no such site")
    return site_id


def _job(site_id: str) -> dict:
    job = P.read_job(_sid(site_id))
    if not job:
        raise HTTPException(404, "no such site")
    return job


def _safe_rel(path: str) -> list[str]:
    """Path segments of a relative URL path, or 404 for anything that could leave its root."""
    if not isinstance(path, str) or len(path) > 300 or "\x00" in path or "\\" in path \
            or path.startswith("/"):
        raise HTTPException(404, "no such file")
    parts = [s for s in path.split("/")]
    if any(s in ("", ".", "..") or s.startswith(".") for s in parts[:-1]) or \
            parts[-1] in (".", "..") or parts[-1].startswith("."):
        raise HTTPException(404, "no such file")
    return parts


def _inside(base: Path, parts: list[str]) -> Path:
    base = base.resolve()
    p = base.joinpath(*parts).resolve() if parts else base
    if not p.is_relative_to(base):
        raise HTTPException(404, "no such file")
    return p


# ---------------------------------------------------------------- sites

class AssetRef(BaseModel):
    id: str = Field(pattern=ASSET_ID.pattern)
    role: Literal["hero", "support"] | None = None


class SiteIn(BaseModel):
    topic: str = Field(min_length=2, max_length=500)
    brief: str = Field(default="", max_length=8000)
    language: str = Field(default="中文", max_length=40)
    site_type: Literal["auto", "showcase", "story", "place", "brand"] = "auto"
    style_preset: str = Field(default="auto", pattern=r"^[a-z0-9][a-z0-9-]{0,31}$")
    assets: list[AssetRef] = Field(default_factory=list, max_length=8)
    sections: int = Field(default=6, ge=4, le=10)
    sample_review: bool = False
    record: bool = False
    record_seconds: int = Field(default=30, ge=5, le=120)
    local_only: bool = False


def summary(job: dict) -> dict:
    keys = ("id", "topic", "title", "site_type", "site_type_resolved", "style_preset", "preset_id",
            "status", "created", "updated", "sections", "eval", "deploy", "recorded", "local_only")
    return {k: job.get(k) for k in keys} | {
        "preview_url": f"/sites/{job['id']}/" if job.get("dist") else None}


@router.get("")
def list_sites():
    return [summary(j) for j in P.list_jobs()]


@router.post("", status_code=201)
def create_site(body: SiteIn):
    if body.style_preset != "auto" and body.style_preset not in P.preset_ids():
        raise HTTPException(422, f"unknown style preset: {body.style_preset}")
    ids = [a.id for a in body.assets]
    if len(set(ids)) != len(ids):
        raise HTTPException(422, "模型重复")
    rows = []
    for a in body.assets:
        meta = _load_asset(a.id)
        if not meta:
            raise HTTPException(422, f"no such asset: {a.id}")
        rows.append({"id": a.id, "role": a.role, "deploy_ok": meta.get("deploy_ok")})
    if rows and not any(r["role"] == "hero" for r in rows) and rows[0]["role"] is None:
        rows[0]["role"] = "hero"
    for r in rows:
        r["role"] = r["role"] or "support"
    local_only = body.local_only or any(r["deploy_ok"] is False for r in rows)
    try:
        return P.create_job(P.new_id(), body.topic.strip(), body.brief.strip(),
                            language=body.language, site_type=body.site_type,
                            style_preset=body.style_preset,
                            assets=[{"id": r["id"], "role": r["role"]} for r in rows],
                            sections=body.sections, sample_review=body.sample_review,
                            record=body.record, record_seconds=body.record_seconds,
                            local_only=local_only)
    except ValueError as e:
        raise HTTPException(422, str(e)) from None


# ---------------------------------------------------------------- presets

@router.get("/presets")
def presets():
    out = []
    for pid in P.preset_ids():
        p = P.load_preset(pid) or {}
        out.append({"id": pid, "name": p.get("name") or pid, "summary": p.get("summary", ""),
                    "best_for": p.get("best_for") or [], "palette": p.get("palette") or {},
                    "layout": p.get("layout")})
    return out


# ---------------------------------------------------------------- assets

def _assets_mod():
    from . import assets
    return assets


def _load_asset(aid: str) -> dict:
    if not ASSET_ID.fullmatch(aid or ""):
        return {}
    try:
        return _assets_mod().load_asset(aid) or {}
    except Exception:  # noqa: BLE001 - KeyError / FileNotFoundError / not built yet
        return {}


def _assets_root() -> Path:
    A = _assets_mod()
    root = getattr(A, "ROOT", None)
    return Path(root) if root else P.ROOT / "_assets"


def asset_public(m: dict) -> dict:
    keys = ("id", "name", "source", "uid", "author", "author_url", "url", "license", "license_url",
            "deploy_ok", "attribution", "real_size_m", "bbox_m", "raw", "web", "created")
    out = {k: m.get(k) for k in keys}
    out["parts"] = len(m.get("parts") or [])
    out["named_parts"] = [p.get("label") or p.get("name") for p in m.get("parts") or []
                          if p.get("source") == "vision"]
    out["owner_confirmed"] = m.get("owner_confirmed")
    out["needs_owner"] = m.get("source") in ("library", "upload", "mesh") and not str(m.get("license") or "").strip()
    out["thumb_url"] = f"/api/sites/assets/{m['id']}/thumb" if m.get("thumb") else None
    return out


@router.get("/assets")
def list_assets():
    A = _assets_mod()
    if callable(getattr(A, "list_assets", None)):
        metas = A.list_assets()
    else:
        metas = []
        root = _assets_root()
        for p in sorted(root.glob("*/asset.json")) if root.exists() else []:
            try:
                metas.append(json.loads(p.read_text()))
            except (OSError, ValueError):
                continue
    return [asset_public(m) for m in metas if isinstance(m, dict) and m.get("id")]


@router.get("/assets/library")
def library_models():
    from ..assets import store
    return [{"id": m["id"], "name": m.get("name"), "size": m.get("size"),
             "thumb_url": f"/api/assets/{m['id']}/thumb" if m.get("thumb") else None,
             "source": m.get("source")} for m in store.list_all("model")]


class RealSize(BaseModel):
    axis: Literal["length", "height", "width", "diameter"]
    value: float = Field(gt=0, le=10000)


class LibraryIn(BaseModel):
    asset_id: str = Field(pattern=r"^asset_[0-9]{8}-[0-9]{6}-[0-9a-f]{6}$")
    real_size_m: Optional[RealSize] = None
    license: str = Field(default="", max_length=100)
    author: str = Field(default="", max_length=200)


def _err(e: Exception, what: str):
    """Import failures -> 422 with the part's message (they never hold the token)."""
    status = getattr(e, "status", None) or (403 if isinstance(e, PermissionError) else 422)
    return HTTPException(status, f"{what}失败：{str(e)[:300]}")


@router.post("/assets/library", status_code=201)
def import_library(body: LibraryIn):
    from ..assets import store
    m = store.get(body.asset_id)
    if not m or m.get("kind") != "model":
        raise HTTPException(404, "no such library model")
    try:
        path = store.asset_path(body.asset_id)
    except KeyError:
        raise HTTPException(404, "no such library model") from None
    src = m.get("source") or {}
    meta = {"name": m.get("name") or body.asset_id, "source": "library", "library_id": body.asset_id,
            "license": body.license or (src.get("license") if isinstance(src, dict) else None) or "",
            "author": body.author or "",
            "real_size_m": body.real_size_m.model_dump() if body.real_size_m else None}
    try:
        return asset_public(_assets_mod().import_glb(path, meta))
    except Exception as e:  # noqa: BLE001
        raise _err(e, "导入") from None


def sketchfab_uid(s: str) -> str | None:
    s = (s or "").strip()
    if re.fullmatch(r"[0-9a-f]{32}", s):
        return s
    if not re.match(r"^https://(www\.)?sketchfab\.com/", s):
        return None
    m = SKETCHFAB_UID.search(s.split("?")[0].split("#")[0] + "/")
    return m.group(1) if m else None


def sketchfab_token() -> str:
    """Settings -> env SKETCHFAB_TOKEN -> ~/.env (contract §11). Never logged or returned."""
    try:
        from ..settings import store
        tok = (store.get("sketchfab") or {}).get("token")
        if tok:
            return str(tok)
    except Exception:  # noqa: BLE001 - no such settings file yet
        pass
    if os.environ.get("SKETCHFAB_TOKEN"):
        return os.environ["SKETCHFAB_TOKEN"]
    env = Path.home() / ".env"
    try:
        for line in env.read_text().splitlines():
            k, _, v = line.strip().partition("=")
            if k.strip().removeprefix("export ").strip() == "SKETCHFAB_TOKEN":
                return v.strip().strip('"').strip("'")
    except OSError:
        pass
    return ""


def fetch_sketchfab_meta(uid: str) -> dict:
    """GET /v3/models/<uid> (public metadata; no token needed)."""
    req = urllib.request.Request(SKETCHFAB_API + uid, headers={"User-Agent": "evp-site/1"})
    with urllib.request.urlopen(req, timeout=20) as r:  # noqa: S310 - fixed https host
        return json.loads(r.read())


@router.get("/assets/sketchfab/info")
def sketchfab_info(url: str):
    uid = sketchfab_uid(url)
    if not uid:
        raise HTTPException(422, "不是 Sketchfab 模型链接")
    try:
        m = fetch_sketchfab_meta(uid)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(502, f"读取 Sketchfab 失败：{str(e)[:200]}") from None
    lic = m.get("license") or {}
    label = lic.get("label") if isinstance(lic, dict) else str(lic or "")
    meta = {"license": label, "license_slug": lic.get("slug") if isinstance(lic, dict) else None,
            "uid": uid, "name": m.get("name")}
    ok, dep, why = _assets_mod().check_license(meta)
    thumbs = sorted(((m.get("thumbnails") or {}).get("images") or []), key=lambda t: t.get("width", 0))
    thumb = next((t["url"] for t in thumbs if t.get("width", 0) >= 256), thumbs[-1]["url"] if thumbs else None)
    user = m.get("user") or {}
    return {"uid": uid, "name": m.get("name"), "author": user.get("username"),
            "author_url": user.get("profileUrl"), "url": m.get("viewerUrl"),
            "license": label, "license_url": lic.get("url") if isinstance(lic, dict) else None,
            "faces": m.get("faceCount"), "downloadable": bool(m.get("isDownloadable")),
            "thumbnail": thumb, "allowed": ok, "deploy_ok": dep, "reason": why,
            "token": bool(sketchfab_token())}


class SketchfabIn(BaseModel):
    url: str = Field(min_length=10, max_length=300)
    real_size_m: Optional[RealSize] = None


@router.post("/assets/sketchfab", status_code=201)
def import_sketchfab(body: SketchfabIn):
    uid = sketchfab_uid(body.url)
    if not uid:
        raise HTTPException(422, "不是 Sketchfab 模型链接")
    tok = sketchfab_token()
    if not tok:
        raise HTTPException(409, "没有配置 Sketchfab API token（设置或环境变量 SKETCHFAB_TOKEN）")
    try:
        m = _assets_mod().import_sketchfab(
            uid, tok, real_size_m=body.real_size_m.model_dump() if body.real_size_m else None)
    except Exception as e:  # noqa: BLE001
        raise _err(e, "导入") from None
    return asset_public(m)


@router.post("/assets/upload", status_code=201)
def upload_asset(file: UploadFile = File(...), name: str = Form("", max_length=200),
                 license: str = Form("", max_length=100), author: str = Form("", max_length=200),
                 author_url: str = Form("", max_length=300),
                 axis: str = Form("", pattern=r"^(|length|height|width|diameter)$"),
                 value: float = Form(0, ge=0, le=10000)):
    tmp_dir = P.ROOT / ".uploads"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    tmp = tmp_dir / f"{uuid.uuid4().hex}.glb"
    filename = Path(file.filename or "upload.glb").name
    try:
        n = 0
        with open(tmp, "wb") as out:
            while chunk := file.file.read(1 << 20):
                n += len(chunk)
                if n > MAX_UPLOAD:
                    raise HTTPException(413, "文件超过 200 MB")
                out.write(chunk)
        with open(tmp, "rb") as f:
            if f.read(4) != b"glTF":
                raise HTTPException(415, "只接受 GLB（glTF 2.0 二进制）文件")
        meta = {"name": name or Path(filename).stem or "上传模型", "source": "upload",
                "license": license, "author": author, "author_url": author_url,
                "real_size_m": {"axis": axis, "value": value} if axis and value > 0 else None}
        try:
            m = _assets_mod().import_glb(tmp, meta)
        except Exception as e:  # noqa: BLE001
            raise _err(e, "导入") from None
    finally:
        tmp.unlink(missing_ok=True)
    return asset_public(m)


@router.get("/assets/{aid}")
def get_asset(aid: str):
    m = _load_asset(aid)
    if not m:
        raise HTTPException(404, "no such asset")
    return asset_public(m) | {"parts": m.get("parts") or []}


class OwnerIn(BaseModel):
    confirmed: bool


@router.post("/assets/{aid}/owner")
def confirm_owner(aid: str, body: OwnerIn):
    """The user confirms (or withdraws) owning an unlicensed library / upload / image-to-3D
    model; deploy_ok follows it (asset.json owner_confirmed)."""
    if not _load_asset(aid):
        raise HTTPException(404, "no such asset")
    try:
        m = _assets_mod().confirm_owner(aid, body.confirmed)
    except Exception as e:  # noqa: BLE001
        raise _err(e, "确认版权") from None
    return asset_public(m)


@router.get("/assets/{aid}/thumb")
def asset_thumb(aid: str):
    m = _load_asset(aid)
    if not m or not m.get("thumb"):
        raise HTTPException(404, "no thumbnail")
    base = _assets_root() / aid
    p = _inside(base, _safe_rel(str(m["thumb"])))
    if not p.is_file():
        raise HTTPException(404, "no thumbnail")
    return FileResponse(p)


# ---------------------------------------------------------------- one site

@router.get("/{site_id}")
def get_site(site_id: str):
    job = _job(site_id)
    metas = P.used_assets(site_id) if job.get("assets") else []
    return job | {"preview_url": f"/sites/{site_id}/" if (P.site_dir(site_id) / "dist" / "index.html").exists() else None,
                  "credits": P.credits_rows(metas),
                  "credits_url": f"/sites/{site_id}/credits.html"
                  if (P.site_dir(site_id) / "dist" / "credits.html").exists() else None}


@router.delete("/{site_id}")
def delete_site(site_id: str):
    job = _job(site_id)
    if job.get("status") in P.LIVE or (job.get("deploy") or {}).get("status") == "running" \
            or (P.step_of(job, "record") or {}).get("status") == "running":
        raise HTTPException(409, "site is still running")
    P.delete_job(site_id)
    return {"deleted": site_id}


class SampleReviewIn(BaseModel):
    action: Literal["approve", "revise"]
    note: str = Field(default="", max_length=2000)


@router.post("/{site_id}/sample-review")
def sample_review(site_id: str, body: SampleReviewIn):
    job = _job(site_id)
    if job.get("status") != "waiting_review":
        raise HTTPException(409, "site is not waiting for a sample review")
    P.write_decision(site_id, body.action, body.note)
    return {"ok": True}


@router.get("/{site_id}/files")
def files_index(site_id: str):
    _job(site_id)
    d = P.site_dir(site_id)
    out = {}
    for top in sorted(FILE_TOPS):
        p = d / top
        if p.is_dir():
            out[top] = sorted(x.name for x in p.iterdir()
                              if x.is_file() and x.suffix.lower() in FILE_TYPES)[:300]
        elif p.is_file():
            out.setdefault("", []).append(top)
    return out


@router.get("/{site_id}/files/{path:path}")
def site_file(site_id: str, path: str):
    _job(site_id)
    parts = _safe_rel(path)
    if parts[0] not in FILE_TOPS or (len(parts) == 1 and parts[0] not in FILE_TOPS - {
            "research", "design", "sections", "review", "eval", "stills"}):
        raise HTTPException(404, "no such file")
    ext = Path(parts[-1]).suffix.lower()
    if ext not in FILE_TYPES:
        raise HTTPException(404, "no such file")
    p = _inside(P.site_dir(site_id), parts)
    if not p.is_file():
        raise HTTPException(404, "not ready")
    if FILE_TYPES[ext].startswith(("text/", "application/json")):
        return PlainTextResponse(p.read_text(errors="replace"), media_type=FILE_TYPES[ext])
    return FileResponse(p, media_type=FILE_TYPES[ext])


class DeployIn(BaseModel):
    confirm: bool = False


@router.post("/{site_id}/deploy", status_code=202)
def deploy_site(site_id: str, body: DeployIn):
    job = _job(site_id)
    if body.confirm is not True:
        raise HTTPException(400, "部署需要确认（confirm: true）")
    if (job.get("deploy") or {}).get("status") == "running":
        raise HTTPException(409, "正在部署")
    from . import deploy as DEP
    try:
        DEP.check(site_id)
    except DEP.DeployRefused as e:
        raise HTTPException(409, str(e)) from None
    job["deploy"] = {"status": "running", "started": time.time()}
    P.save(job)

    def go():
        note = P.Note(P.site_dir(site_id))
        try:
            r = DEP.deploy(site_id, log=note)
        except Exception as e:  # noqa: BLE001
            note(traceback.format_exc())
            r = {"status": "failed", "error": str(e)[:300]}
        j = P.read_job(site_id)
        if j:
            j["deploy"] = r
            P.save(j)
    threading.Thread(target=go, daemon=True).start()
    return job["deploy"]


class RecordIn(BaseModel):
    seconds: int = Field(default=30, ge=5, le=120)
    to_library: bool = False


@router.post("/{site_id}/record", status_code=202)
def record_site(site_id: str, body: RecordIn):
    job = _job(site_id)
    if job.get("status") != "done":
        raise HTTPException(409, "网站还没有制作完成")
    if (P.step_of(job, "record") or {}).get("status") == "running":
        raise HTTPException(409, "正在录屏")
    if not (P.site_dir(site_id) / "dist" / "index.html").exists():
        raise HTTPException(409, "没有 dist/index.html")
    return P.start_record(site_id, body.seconds, body.to_library)


# ---------------------------------------------------------------- static preview
# Outside the /api/sites prefix: appended as a raw route so main.py needs only
# include_router(router). Read only, from dist/ only.

PREVIEW_TYPES = {".js": "text/javascript", ".mjs": "text/javascript", ".glb": "model/gltf-binary",
                 ".ktx2": "image/ktx2", ".wasm": "application/wasm", ".webp": "image/webp",
                 ".html": "text/html; charset=utf-8", ".json": "application/json",
                 ".css": "text/css", ".svg": "image/svg+xml", ".png": "image/png",
                 ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".mp4": "video/mp4",
                 ".txt": "text/plain; charset=utf-8", ".woff2": "font/woff2", ".bin": "application/octet-stream"}


def preview(site_id: str, path: str = ""):
    if not P.valid_id(site_id):
        raise HTTPException(404, "no such site")
    dist = P.site_dir(site_id) / "dist"
    if not dist.is_dir():
        raise HTTPException(404, "not built")
    if not path or path.endswith("/"):
        path += "index.html"
    p = _inside(dist, _safe_rel(path))
    if p.is_dir():
        p = p / "index.html"
    if not p.is_file():
        raise HTTPException(404, "no such file")
    ext = p.suffix.lower()
    if ext not in PREVIEW_TYPES:
        raise HTTPException(404, "no such file")
    return FileResponse(p, media_type=PREVIEW_TYPES[ext],
                        headers={"Cache-Control": "no-cache", "X-Content-Type-Options": "nosniff"})


router.routes.append(APIRoute("/sites/{site_id}/{path:path}", preview, methods=["GET"],
                              include_in_schema=False))
