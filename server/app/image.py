"""Client for the image module on Microsoft Foundry (gpt-image-2.6-sunburst), keyless.

Spec: docs/FOUNDRY_MEDIA.md. Same call shape as the retired GPU EC2 backend. The API accepts
sizes divisible by 16, so 16:9 / 9:16 are requested at 1920x1088 / 1088x1920 and cropped.
The deployment allows 1 request per minute: HTTP 429 is retried after Retry-After (or 60 s).
"""
import base64
import io
import os
import time

import httpx

from . import foundry

DEFAULT_MODEL = "gpt-image-2.6-sunburst"
# ratio -> (requested size, final size)
SIZES = {"16:9": ((1920, 1088), (1920, 1080)),
         "9:16": ((1088, 1920), (1080, 1920)),
         "1:1": ((1440, 1440), (1440, 1440))}


def _model() -> str:
    return os.environ.get("EVP_IMAGE_MODEL", "").strip() or DEFAULT_MODEL


def _base() -> str:
    return f"https://{foundry.env('EVP_FOUNDRY_IMAGE_RESOURCE')}.openai.azure.com/openai/v1"


def status() -> dict:
    """Same dict shape as before; state is 'ready' when configured else 'unavailable'."""
    st = {"deployed": True, "state": "ready", "instances": 1, "desired": 1,
          "instance_type": _model(), "backend": "foundry"}
    try:
        foundry.env("EVP_FOUNDRY_IMAGE_RESOURCE")
    except RuntimeError as e:
        st.update(deployed=False, state="unavailable", instances=0, desired=0, error=str(e))
    return st


def _post(path: str, timeout: float, on_wait, **kw) -> dict:
    """POST with a bearer token; retry 429 until `timeout`; raise with the API's message."""
    t0 = time.time()
    while True:
        r = httpx.post(f"{_base()}/{path}", headers={"Authorization": f"Bearer {foundry.token()}"},
                       timeout=max(30.0, min(float(timeout), 600.0)), **kw)
        if r.status_code == 429:
            try:
                wait = float(r.headers.get("Retry-After") or 60)
            except ValueError:
                wait = 60.0
            wait = max(wait, 1.0)
            if time.time() - t0 + wait > timeout:
                raise TimeoutError(f"image: still rate limited after {int(time.time() - t0)}s")
            end = time.time() + wait
            while time.time() < end:
                if on_wait:
                    on_wait(int(time.time() - t0))
                time.sleep(min(5.0, max(0.0, end - time.time())))
            continue
        if r.status_code >= 400:
            try:
                msg = r.json()["error"]["message"]
            except Exception:  # noqa: BLE001
                msg = r.text[:300]
            raise RuntimeError(f"image: HTTP {r.status_code}: {msg}")
        return r.json()


def _finish(b64: str, final: tuple, rgba: bool) -> bytes:
    from PIL import Image
    im = Image.open(io.BytesIO(base64.b64decode(b64)))
    if rgba:
        im = im.convert("RGBA")
    if im.size != final:
        w, h = final
        if im.width >= w and im.height >= h:  # crop the 16-alignment padding, centred
            x, y = (im.width - w) // 2, (im.height - h) // 2
            im = im.crop((x, y, x + w, y + h))
        else:
            im = im.resize(final)
    out = io.BytesIO()
    im.save(out, "PNG")
    return out.getvalue()


def generate(prompt: str, ratio: str = "16:9", mode: str = "t2i", seed: int = 42,
             steps: int = 40, n: int = 1, timeout: int = 2400, on_wait=None,
             images: list | None = None) -> list:
    """Blocking: returns a list of PNG bytes. `steps` and `seed` are ignored (not in the API).
    `images` (PNG bytes) are the reference images for mode='edit'."""
    if ratio not in SIZES:
        raise ValueError(f"image: unsupported ratio {ratio!r}")
    if mode not in ("t2i", "rgba", "edit"):
        raise ValueError(f"image: unsupported mode {mode!r}")
    req, final = SIZES[ratio]
    size = f"{req[0]}x{req[1]}"
    if mode == "edit":
        if not images:
            raise NotImplementedError("image: mode 'edit' needs reference images (images=[png, ...])")
        files = [("image[]", (f"ref{i}.png", b, "image/png")) for i, b in enumerate(images)]
        res = _post("images/edits", timeout, on_wait, files=files,
                    data={"model": _model(), "prompt": prompt, "size": size, "n": str(n)})
    else:
        body = {"model": _model(), "prompt": prompt, "size": size, "n": n}
        if mode == "rgba":
            body["background"] = "transparent"
        res = _post("images/generations", timeout, on_wait, json=body)
    return [_finish(d["b64_json"], final, mode == "rgba") for d in res["data"]]
