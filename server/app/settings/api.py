"""HTTP API for the settings page: /api/settings/*.

Write actions are only: start/stop a module's GPU worker (POST, module name checked
against infra/gpu_ec2/modules/*.json, only GpuEC2.ensure_running()/stop() are called) and
the two user settings files. No credential ever leaves the server.
"""
from typing import Literal
from concurrent.futures import ThreadPoolExecutor

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from ..gpu_ec2 import NoCapacity
from . import aws, store

router = APIRouter(prefix="/api/settings", tags=["settings"])


def _module(module: str) -> str:
    if module not in aws.modules():
        raise HTTPException(404, "no such module")
    return module


@router.get("/deploy")
def deploy():
    with ThreadPoolExecutor(max_workers=4) as ex:
        cards = ex.map(aws.card, aws.modules())
        sm = ex.submit(aws.sagemaker)
        return {"modules": list(cards), "sagemaker": sm.result()}


@router.get("/deploy/{module}")
def deploy_one(module: str):
    return aws.card(_module(module))


@router.get("/deploy/{module}/prices")
def deploy_prices(module: str, refresh: bool = False):
    try:
        rows, ts = aws.prices(_module(module), refresh)
    except HTTPException:
        raise
    except Exception as e:  # noqa: BLE001
        raise HTTPException(502, f"pricing: {str(e)[:300]}")
    return {"capacity": rows, "ts": ts}


@router.get("/deploy/{module}/log")
def deploy_log(module: str, instance_id: str = "", lines: int = 50):
    try:
        return aws.worker_log(_module(module), instance_id, max(1, min(lines, 500)))
    except ValueError as e:
        raise HTTPException(422, str(e))
    except HTTPException:
        raise
    except Exception as e:  # noqa: BLE001
        raise HTTPException(502, f"log: {str(e)[:300]}")


@router.post("/deploy/{module}/start")
def deploy_start(module: str):
    g = aws.gpu(_module(module))
    try:
        iid = g.ensure_running()
    except NoCapacity as e:
        raise HTTPException(503, str(e)[:600])
    except Exception as e:  # noqa: BLE001
        raise HTTPException(502, f"start: {str(e)[:300]}")
    return {"module": module, "instance_id": iid, "launch": getattr(g, "last_launch", None)}


@router.post("/deploy/{module}/stop")
def deploy_stop(module: str):
    try:
        ids = aws.gpu(_module(module)).stop()
    except HTTPException:
        raise
    except Exception as e:  # noqa: BLE001
        raise HTTPException(502, f"stop: {str(e)[:300]}")
    return {"module": module, "terminated": ids}


@router.get("/cost")
def cost(refresh: bool = False):
    return aws.cost(refresh)


@router.get("/model-cache")
def model_cache(refresh: bool = False):
    return aws.model_cache(refresh)


@router.get("/account")
def account():
    return aws.account()


class NotificationsIn(BaseModel):
    in_app: bool
    browser: bool


class UiIn(BaseModel):
    theme: Literal["light", "dark", "auto"]
    density: Literal["comfortable", "compact"]


@router.get("/notifications")
def notifications_get():
    return store.get("notifications")


@router.put("/notifications")
def notifications_put(body: NotificationsIn):
    return store.put("notifications", body.model_dump())


class SketchfabIn(BaseModel):
    token: str = Field("", max_length=200)


def _mask(tok: str) -> str:
    return ("•" * 8 + tok[-4:]) if len(tok) > 8 else ("•" * len(tok))


def sketchfab_status() -> dict:
    """Where the Sketchfab token comes from, masked (the token itself never leaves the server)."""
    import os
    tok = (store.get("sketchfab").get("token") or "").strip()
    if tok:
        return {"configured": True, "source": "settings", "masked": _mask(tok)}
    from ..site import assets as site_assets
    env = site_assets.read_token()
    if env:
        return {"configured": True, "source": "env" if os.environ.get("SKETCHFAB_TOKEN") else "dotenv",
                "masked": _mask(env)}
    return {"configured": False, "source": None, "masked": ""}


@router.get("/sketchfab")
def sketchfab_get():
    return sketchfab_status()


@router.put("/sketchfab")
def sketchfab_put(body: SketchfabIn):
    """Saves the token (an empty string clears it, falling back to the environment)."""
    tok = body.token.strip()
    if tok and (len(tok) < 16 or not tok.isalnum()):
        raise HTTPException(422, "Sketchfab API token 应该是一串字母和数字")
    store.put("sketchfab", {"token": tok})
    return sketchfab_status()


class SunoIn(BaseModel):
    api_key: str | None = Field(None, max_length=300)  # None keeps the saved key
    base_url: str = Field("", max_length=300)


def suno_status() -> dict:
    """Suno key status, masked (the key itself never leaves the server)."""
    from .. import suno
    c = suno.config()
    return {"configured": bool(c["api_key"]), "source": c["source"],
            "masked": _mask(c["api_key"]) if c["api_key"] else "", "base_url": c["base_url"],
            "in_use": False}  # background music stays on YuE2


@router.get("/suno")
def suno_get():
    return suno_status()


@router.put("/suno")
def suno_put(body: SunoIn):
    """Saves the key and base URL (an empty key clears it, falling back to the environment)."""
    base = body.base_url.strip().rstrip("/")
    key = store.get("suno")["api_key"] if body.api_key is None else body.api_key.strip()
    if key and (len(key) < 16 or any(c.isspace() for c in key)):
        raise HTTPException(422, "Suno API key 应该是一串不含空格的字符（至少 16 位）")
    if base and not base.startswith("https://"):
        raise HTTPException(422, "Base URL 需要以 https:// 开头")
    store.put("suno", {"api_key": key, "base_url": base})
    return suno_status()


@router.get("/ui")
def ui_get():
    return store.get("ui")


@router.put("/ui")
def ui_put(body: UiIn):
    return store.put("ui", body.model_dump())
