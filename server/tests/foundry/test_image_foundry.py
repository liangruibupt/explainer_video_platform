"""Unit tests for the Foundry image backend: HTTP and credential are mocked (no network)."""
import base64
import io

import httpx
import pytest
from PIL import Image

from app import foundry, image


def _png(size, mode="RGB"):
    b = io.BytesIO()
    Image.new(mode, size, (10, 20, 30, 0) if mode == "RGBA" else (10, 20, 30)).save(b, "PNG")
    return b.getvalue()


def _resp(code=200, size=(1920, 1088), mode="RGB", headers=None, err=None):
    if err:
        return httpx.Response(code, json={"error": {"message": err}}, headers=headers)
    if code != 200:
        return httpx.Response(code, headers=headers, text="rate")
    return httpx.Response(200, json={"data": [{"b64_json": base64.b64encode(_png(size, mode)).decode()}]})


@pytest.fixture(autouse=True)
def env(monkeypatch):
    monkeypatch.setenv("EVP_FOUNDRY_IMAGE_RESOURCE", "res")
    monkeypatch.delenv("EVP_IMAGE_MODEL", raising=False)
    monkeypatch.setattr(foundry, "token", lambda: "tok")
    monkeypatch.setattr(image.time, "sleep", lambda s: None)


@pytest.fixture
def calls(monkeypatch):
    class Seen(list):
        queue: list

    seen, queue = Seen(), []

    def post(url, **kw):
        seen.append((url, kw))
        return queue.pop(0)
    monkeypatch.setattr(image.httpx, "post", post)
    seen.queue = queue
    return seen


@pytest.mark.parametrize("ratio,req,final", [("16:9", "1920x1088", (1920, 1080)),
                                             ("9:16", "1088x1920", (1080, 1920)),
                                             ("1:1", "1440x1440", (1440, 1440))])
def test_t2i_sizes(calls, ratio, req, final):
    w, h = map(int, req.split("x"))
    calls.queue.append(_resp(size=(w, h)))
    out = image.generate("p", ratio=ratio)
    assert Image.open(io.BytesIO(out[0])).size == final
    url, kw = calls[0]
    assert url.endswith("/openai/v1/images/generations") and "res.openai.azure.com" in url
    assert kw["json"] == {"model": "gpt-image-2.6-sunburst", "prompt": "p", "size": req, "n": 1}
    assert kw["headers"]["Authorization"] == "Bearer tok"


def test_rgba_has_alpha(calls):
    calls.queue.append(_resp(size=(1440, 1440), mode="RGBA"))
    out = image.generate("p", ratio="1:1", mode="rgba")
    assert Image.open(io.BytesIO(out[0])).mode == "RGBA"
    assert calls[0][1]["json"]["background"] == "transparent"


def test_429_retries_with_retry_after_and_on_wait(calls):
    calls.queue += [_resp(429, headers={"Retry-After": "7"}), _resp()]
    waits = []
    out = image.generate("p", on_wait=waits.append)
    assert len(out) == 1 and len(calls) == 2 and waits


def test_429_default_60s_then_timeout(calls):
    calls.queue += [_resp(429)]
    with pytest.raises(TimeoutError):
        image.generate("p", timeout=30)


def test_http_error_message(calls):
    calls.queue.append(_resp(400, err="bad size"))
    with pytest.raises(RuntimeError, match="400.*bad size"):
        image.generate("p")


def test_edit_needs_images_and_posts_multipart(calls):
    with pytest.raises(NotImplementedError):
        image.generate("p", mode="edit")
    calls.queue.append(_resp())
    image.generate("p", mode="edit", images=[_png((8, 8))])
    url, kw = calls[0]
    assert url.endswith("/openai/v1/images/edits") and kw["files"][0][0] == "image[]"


def test_status(monkeypatch):
    s = image.status()
    assert s["backend"] == "foundry" and s["state"] == "ready" and s["deployed"]
    monkeypatch.delenv("EVP_FOUNDRY_IMAGE_RESOURCE")
    s = image.status()
    assert s["state"] == "unavailable" and "EVP_FOUNDRY_IMAGE_RESOURCE" in s["error"]
    assert {"deployed", "state", "instances", "desired", "instance_type"} <= set(s)
