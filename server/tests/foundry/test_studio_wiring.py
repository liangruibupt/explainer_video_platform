"""F3: studio wiring. Status shape, per-request video model, workflow node model param."""
import time
import types

import pytest
from fastapi.testclient import TestClient

from app import image, main, media, video
from app.workflows import nodes
from app.workflows.validate import validate


@pytest.fixture
def client():
    return TestClient(main.app)


def _wait_done(client, item_id):
    for _ in range(100):
        s = client.get(f"/api/videos/{item_id}").json()
        if s["status"] in ("done", "failed"):
            return s
        time.sleep(0.05)
    raise AssertionError("video item never finished")


def _post_video(client, monkeypatch, body):
    calls = []

    def fake(prompt, **kw):
        calls.append(kw)
        return b"MP4"
    monkeypatch.setattr(video, "generate", fake)
    r = client.post("/api/videos", json={"prompt": "a cat walks", **body})
    assert r.status_code == 201, r.text
    assert _wait_done(client, r.json()["id"])["status"] == "done"
    return calls


def test_video_post_without_model_uses_default(client, monkeypatch):
    calls = _post_video(client, monkeypatch, {})
    assert calls[0]["model"] is None


@pytest.mark.parametrize("m", ["Fal-Kling-V3-Pro", "Fal-MiniMax-H3-Max"])
def test_video_post_with_model_reaches_generate(client, monkeypatch, m):
    assert _post_video(client, monkeypatch, {"model": m})[0]["model"] == m


def test_video_post_rejects_unknown_model(client):
    assert client.post("/api/videos", json={"prompt": "a cat", "model": "nope"}).status_code == 422


@pytest.mark.parametrize("path,mod,env", [("/api/image/status", image, "EVP_FOUNDRY_IMAGE_RESOURCE"),
                                          ("/api/video/status", video, "EVP_FOUNDRY_VIDEO_RESOURCE")])
def test_status_shape(client, monkeypatch, path, mod, env):
    monkeypatch.setenv(env, "res")
    j = client.get(path).json()
    assert j["backend"] == "foundry" and j["state"] == "ready" and j["deployed"] is True
    for k in ("instances", "desired", "instance_type"):
        assert k in j
    monkeypatch.delenv(env)
    j = client.get(path).json()
    assert j["backend"] == "foundry" and j["state"] == "unavailable" and j["error"]


def _wf(params):
    return {"name": "t", "nodes": [{"id": "v", "type": "video.h3", "params": {"prompt": "x", **params}}],
            "edges": []}


def test_workflow_node_validates_model():
    assert validate(_wf({"model": "Fal-Kling-V3-Pro"}), {"video"}) == []
    assert validate(_wf({}), {"video"}) == []
    errs = validate(_wf({"model": "bogus"}), {"video"})
    assert [e["code"] for e in errs] == ["bad_param"]


@pytest.mark.parametrize("model,expected", [("", None), ("Fal-Kling-V3-Pro", "Fal-Kling-V3-Pro")])
def test_workflow_node_passes_model(monkeypatch, tmp_path, model, expected):
    seen = {}
    monkeypatch.setattr(video, "generate", lambda prompt, **kw: seen.update(kw) or b"MP4")
    ctx = types.SimpleNamespace(dir=tmp_path, on_wait=None)
    p = nodes.effective_params("video.h3", {"prompt": "x", "model": model})
    nodes.NODES["video.h3"]["run"]({}, p, ctx)
    assert seen["model"] == expected
