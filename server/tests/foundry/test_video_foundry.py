"""Video backend on fal/Foundry: HTTP and credential are mocked (no network)."""
import base64
import json

import httpx
import pytest

from app import video

PNG = b"\x89PNG\r\n\x1a\nfake"


class FakeCred:
    def get_token(self, scope):
        assert scope == "https://cognitiveservices.azure.com/.default"
        return type("T", (), {"token": "tok"})()


@pytest.fixture(autouse=True)
def env(monkeypatch):
    monkeypatch.setenv("EVP_FOUNDRY_VIDEO_RESOURCE", "res")
    monkeypatch.delenv("EVP_VIDEO_MODEL", raising=False)
    monkeypatch.setattr(video, "_credential", FakeCred())
    monkeypatch.setattr(video, "POLL_INTERVAL", 0)


def mock_http(monkeypatch, statuses=("IN_QUEUE", "COMPLETED"), result=None, seen=None):
    seen = seen if seen is not None else []
    result = result if result is not None else {"video": {"url": "https://res.services.ai.azure.com/f/v.mp4"}}
    it = iter(statuses)

    def handler(req: httpx.Request):
        seen.append(req)
        assert req.headers["authorization"] == "Bearer tok"
        if req.method == "POST":
            return httpx.Response(200, json={"request_id": "r1",
                                             "status_url": "https://res.services.ai.azure.com/s",
                                             "response_url": "https://res.services.ai.azure.com/r"})
        if req.url.path == "/s":
            s = next(it)
            return httpx.Response(200, json=s if isinstance(s, dict) else {"status": s})
        if req.url.path == "/r":
            return httpx.Response(200, json=result)
        return httpx.Response(200, content=b"MP4DATA")

    real = httpx.Client
    monkeypatch.setattr(video.httpx, "Client",
                        lambda **kw: real(transport=httpx.MockTransport(handler), **kw))
    return seen


def test_t2v_body_and_flow(monkeypatch):
    seen = mock_http(monkeypatch)
    waits = []
    out = video.generate("a cat", short_edge=480, duration=5.0, on_wait=waits.append)
    assert out == b"MP4DATA"
    post = seen[0]
    assert post.url.path == "/providers/falai/v1/minimax/h3-max/text-to-video"
    assert str(post.url).startswith("https://res.services.ai.azure.com/")
    body = json.loads(post.content)
    assert body == {"model": "Fal-MiniMax-H3-Max", "prompt": "a cat", "resolution": "480P",
                    "duration": 5.0, "prompt_expansion_mode": "disabled"}
    assert len(waits) == 1


def test_i2v_sends_png_data_url(monkeypatch):
    seen = mock_http(monkeypatch, statuses=("COMPLETED",))
    video.generate("x", first_frame=PNG, short_edge=768)
    assert seen[0].url.path.endswith("/minimax/h3-max/image-to-video")
    body = json.loads(seen[0].content)
    assert body["image_url"] == "data:image/png;base64," + base64.b64encode(PNG).decode()
    assert body["resolution"] == "768P"


@pytest.mark.parametrize("edge,res", [(360, "480P"), (480, "480P"), (481, "768P"), (768, "768P"),
                                      (1080, "1080P")])
def test_resolution_mapping(edge, res):
    assert video._minimax_fields("16:9", edge, 5, 7, None)["resolution"] == res


def test_duration_clamped():
    assert video._minimax_fields("16:9", 480, 0.1, 7, None)["duration"] == 0.92
    assert video._minimax_fields("16:9", 480, 99, 7, None)["duration"] == 15.0


def test_failed_status_raises_with_fal_error(monkeypatch):
    mock_http(monkeypatch, statuses=({"status": "FAILED", "error": "bad prompt"},))
    with pytest.raises(RuntimeError, match="bad prompt"):
        video.generate("x")


def test_error_in_result_raises(monkeypatch):
    mock_http(monkeypatch, statuses=("COMPLETED",), result={"error": "nsfw"})
    with pytest.raises(RuntimeError, match="nsfw"):
        video.generate("x")


def test_timeout(monkeypatch):
    mock_http(monkeypatch, statuses=["IN_PROGRESS"] * 50)
    with pytest.raises(TimeoutError):
        video.generate("x", timeout=0)


def test_submit_http_error(monkeypatch):
    real = httpx.Client
    monkeypatch.setattr(video.httpx, "Client", lambda **kw: real(
        transport=httpx.MockTransport(lambda r: httpx.Response(403, text="denied")), **kw))
    with pytest.raises(RuntimeError, match="403"):
        video.generate("x")


def test_unknown_model_lists_supported():
    with pytest.raises(ValueError, match="Fal-MiniMax-H3-Max"):
        video.generate("x", model="nope")


def test_env_model_default_and_unknown(monkeypatch):
    monkeypatch.setenv("EVP_VIDEO_MODEL", "bogus")
    with pytest.raises(ValueError):
        video.generate("x")
    assert video.status()["state"] == "unavailable"


def test_status_ready_and_unavailable(monkeypatch):
    s = video.status()
    assert s["backend"] == "foundry" and s["state"] == "ready" and s["deployed"] is True
    assert {"instances", "desired", "instance_type"} <= set(s)
    monkeypatch.delenv("EVP_FOUNDRY_VIDEO_RESOURCE")
    s = video.status()
    assert s["state"] == "unavailable" and "EVP_FOUNDRY_VIDEO_RESOURCE" in s["error"]


KLING = "Fal-Kling-V3-Pro"


def test_kling_t2v_body_and_route(monkeypatch):
    seen = mock_http(monkeypatch, statuses=("COMPLETED",))
    out = video.generate("a cat", aspect="9:16", short_edge=480, duration=5.0, model=KLING)
    assert out == b"MP4DATA"
    assert seen[0].url.path == "/providers/falai/v1/kling/v3/pro/text-to-video"
    assert json.loads(seen[0].content) == {"model": KLING, "prompt": "a cat", "duration": "5",
                                           "aspect_ratio": "9:16"}


def test_kling_i2v_sends_png_data_url(monkeypatch):
    seen = mock_http(monkeypatch, statuses=("COMPLETED",))
    video.generate("x", first_frame=PNG, model=KLING)
    assert seen[0].url.path == "/providers/falai/v1/kling/v3/pro/image-to-video"
    body = json.loads(seen[0].content)
    assert body["start_image_url"] == "data:image/png;base64," + base64.b64encode(PNG).decode()
    assert "aspect_ratio" not in body and "resolution" not in body


@pytest.mark.parametrize("given,want", [(0.5, 3), (2.4, 3), (4.6, 5), (5.0, 5), (7.5, 8),
                                        (15, 15), (99, 15)])
def test_kling_duration_integer_clamped(given, want):
    d = video._kling_fields("16:9", 768, given, 7, None)["duration"]
    assert d == str(want)


@pytest.mark.parametrize("given,want", [("16:9", "16:9"), ("9:16", "9:16"), ("1:1", "1:1"),
                                        ("4:3", "1:1"), ("3:4", "9:16"), ("21:9", "16:9"),
                                        ("junk", "16:9")])
def test_kling_aspect_mapping(given, want):
    assert video._kling_fields(given, 768, 5, 7, None)["aspect_ratio"] == want


def test_kling_env_default(monkeypatch):
    monkeypatch.setenv("EVP_VIDEO_MODEL", KLING)
    assert video.status()["model"] == KLING
