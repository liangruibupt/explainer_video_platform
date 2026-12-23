"""Client for the video module on fal models hosted on Microsoft Foundry (docs/FOUNDRY_MEDIA.md).

Flow: POST <route> -> request_id + status_url/response_url -> poll until COMPLETED ->
GET response_url -> video.url -> download (same host, same bearer token).
Keyless: DefaultAzureCredential only. Resource name comes from EVP_FOUNDRY_VIDEO_RESOURCE.
Adding a model means adding one entry to MODELS with its routes and field mapper.
"""
import base64
import os
import time

import httpx

SCOPE = "https://cognitiveservices.azure.com/.default"
API_PREFIX = "/providers/falai/v1"  # settled by the first live call: the /v1 form works
DEFAULT_MODEL = "Fal-MiniMax-H3-Max"
POLL_INTERVAL = 5.0
_HTTP_TIMEOUT = 120.0

_credential = None


def _minimax_fields(aspect: str, short_edge: int, duration: float, seed: int,
                    first_frame: bytes | None) -> dict:
    """aspect comes from the start image or the model default; seed is not in the schema."""
    resolution = "480P" if short_edge <= 480 else "768P" if short_edge <= 768 else "1080P"
    body = {"resolution": resolution, "duration": min(15.0, max(0.92, float(duration))),
            "prompt_expansion_mode": "disabled"}
    if first_frame:
        body["image_url"] = "data:image/png;base64," + base64.b64encode(first_frame).decode()
    return body


_KLING_ASPECTS = {"16:9": 16 / 9, "9:16": 9 / 16, "1:1": 1.0}


def _kling_aspect(aspect: str) -> str:
    """Kling takes only 16:9, 9:16 or 1:1: pass those through, else pick the nearest ratio."""
    if aspect in _KLING_ASPECTS:
        return aspect
    try:
        w, h = (float(x) for x in aspect.split(":"))
        ratio = w / h
    except (ValueError, ZeroDivisionError):
        return "16:9"
    return min(_KLING_ASPECTS, key=lambda k: abs(_KLING_ASPECTS[k] - ratio))


def _kling_fields(aspect: str, short_edge: int, duration: float, seed: int,
                  first_frame: bytes | None) -> dict:
    """duration: integer seconds 3..15, sent as a string (the live API's enum is '3'..'15'); short_edge and seed are not in the schema.
    Text-to-video sends aspect_ratio; image-to-video takes its shape from the start image."""
    body = {"duration": str(min(15, max(3, int(float(duration) + 0.5))))}
    if first_frame:
        body["start_image_url"] = "data:image/png;base64," + base64.b64encode(first_frame).decode()
    else:
        body["aspect_ratio"] = _kling_aspect(aspect)
    return body


MODELS = {
    "Fal-Kling-V3-Pro": {
        "t2v": "kling/v3/pro/text-to-video",
        "i2v": "kling/v3/pro/image-to-video",
        "fields": _kling_fields,
    },
    "Fal-MiniMax-H3-Max": {
        "t2v": "minimax/h3-max/text-to-video",
        "i2v": "minimax/h3-max/image-to-video",
        "fields": _minimax_fields,
    },
}


def _resource() -> str:
    return os.environ.get("EVP_FOUNDRY_VIDEO_RESOURCE", "").strip()


def _model_name(model: str | None) -> str:
    name = model or os.environ.get("EVP_VIDEO_MODEL", "").strip() or DEFAULT_MODEL
    if name not in MODELS:
        raise ValueError(f"unknown video model {name!r}; supported: {', '.join(sorted(MODELS))}")
    return name


def _token() -> str:
    global _credential
    if _credential is None:
        from azure.identity import DefaultAzureCredential
        _credential = DefaultAzureCredential()
    return _credential.get_token(SCOPE).token


def _headers() -> dict:
    return {"Authorization": f"Bearer {_token()}"}


def _base() -> str:
    res = _resource()
    if not res:
        raise RuntimeError("EVP_FOUNDRY_VIDEO_RESOURCE is not set")
    return f"https://{res}.services.ai.azure.com"


def status() -> dict:
    """UI shape: {'deployed', 'state': ready|unavailable, 'instances', 'desired', 'instance_type',
    'backend': 'foundry'}; 'error' is set when unavailable."""
    out = {"backend": "foundry", "instances": 0, "desired": 0, "instance_type": ""}
    try:
        model = _model_name(None)
    except ValueError as e:
        return {**out, "deployed": False, "state": "unavailable", "error": str(e)}
    if not _resource():
        return {**out, "deployed": False, "state": "unavailable",
                "error": "EVP_FOUNDRY_VIDEO_RESOURCE is not set"}
    return {**out, "deployed": True, "state": "ready", "model": model}


def _raise_for(resp: httpx.Response, what: str) -> None:
    if resp.status_code >= 400:
        raise RuntimeError(f"video {what} failed: HTTP {resp.status_code}: {resp.text[:500]}")


def _error_of(data: dict) -> str | None:
    err = data.get("error") or data.get("detail")
    if err or str(data.get("status", "")).upper() in ("FAILED", "ERROR", "CANCELLED"):
        return str(err or data)[:500]
    return None


def generate(prompt: str, aspect: str = "16:9", short_edge: int = 768, duration: float = 5.0,
             seed: int = 7, first_frame: bytes = None, timeout: int = 3600,
             on_wait=None, model: str = None) -> bytes:
    """Blocking: returns the MP4 bytes."""
    name = _model_name(model)
    spec = MODELS[name]
    base = _base()
    body = {"model": name, "prompt": prompt,
            **spec["fields"](aspect, short_edge, duration, seed, first_frame)}
    route = spec["i2v"] if first_frame else spec["t2v"]
    deadline = time.monotonic() + timeout
    start = time.monotonic()
    with httpx.Client(timeout=_HTTP_TIMEOUT) as http:
        resp = http.post(f"{base}{API_PREFIX}/{route}", json=body, headers=_headers())
        _raise_for(resp, "submit")
        sub = resp.json()
        rid = sub["request_id"]
        model_base = f"{base}{API_PREFIX}/{route.rsplit('/', 1)[0]}"
        status_url = sub.get("status_url") or f"{model_base}/requests/{rid}/status"
        result_url = sub.get("response_url") or f"{model_base}/requests/{rid}"
        while True:
            r = http.get(status_url, headers=_headers())
            _raise_for(r, "status")
            st = r.json()
            err = _error_of(st)
            if err:
                raise RuntimeError(f"video generation failed: {err}")
            if str(st.get("status", "")).upper() == "COMPLETED":
                break
            if time.monotonic() >= deadline:
                raise TimeoutError(f"video generation timed out after {timeout}s (request {rid})")
            if on_wait:
                on_wait(time.monotonic() - start)
            time.sleep(POLL_INTERVAL)
        r = http.get(result_url, headers=_headers())
        _raise_for(r, "result")
        data = r.json()
        err = _error_of(data)
        url = (data.get("video") or {}).get("url")
        if err or not url:
            raise RuntimeError(f"video generation failed: {err or 'no video.url in result'}")
        dl = http.get(url, headers=_headers(), follow_redirects=True)
        _raise_for(dl, "download")
        return dl.content
