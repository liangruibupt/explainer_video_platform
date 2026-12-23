"""F5: image and video workflow nodes run on Foundry, not as GPU jobs."""
import sys
import time
import types

from app import image, video
from app.workflows import agent, engine, store
from app.workflows.nodes import NODES
from app.workflows.validate import validate


def _wf():
    return {"id": "wf_f5", "name": "f5", "nodes": [
        {"id": "a", "type": "input.text", "params": {"text": "a lighthouse"}},
        {"id": "i", "type": "image.qwen", "params": {}},
        {"id": "v", "type": "video.h3", "params": {"model": "Fal-Kling-V3-Pro"}},
        {"id": "oi", "type": "output.save", "params": {}},
        {"id": "ov", "type": "output.save", "params": {}}],
        "edges": [{"from": "a.text", "to": "i.prompt"}, {"from": "a.text", "to": "v.prompt"},
                  {"from": "i.image", "to": "oi.work"}, {"from": "v.video", "to": "ov.work"}]}


def test_image_and_video_nodes_never_touch_gpu(monkeypatch):
    class Boom:
        def __getattr__(self, name):
            raise AssertionError(f"gpu_client.{name} must not be used")
    boom = types.SimpleNamespace(gpu=lambda m: Boom())
    monkeypatch.setitem(sys.modules, "app.gpu_client", boom)
    import app
    monkeypatch.setattr(app, "gpu_client", boom, raising=False)
    monkeypatch.setattr(engine, "WARM_GPUS", True)

    notes, calls = [], []
    real_note = engine.Ctx.note

    def spy(self, msg):
        notes.append(msg)
        real_note(self, msg)
    monkeypatch.setattr(engine.Ctx, "note", spy)

    def fake_image(prompt, on_wait=None, **kw):
        calls.append(("image", prompt))
        on_wait(90)
        return [b"PNG"]

    def fake_video(prompt, on_wait=None, **kw):
        calls.append(("video", kw.get("model")))
        on_wait(5)
        return b"MP4"
    monkeypatch.setattr(image, "generate", fake_image)
    monkeypatch.setattr(video, "generate", fake_video)

    run_id = engine.start(_wf())["id"]
    for _ in range(100):
        r = engine.read_run(run_id)
        if r["status"] in ("done", "failed"):
            break
        time.sleep(0.1)
    assert r["status"] == "done", r["nodes"]
    assert sorted(c[0] for c in calls) == ["image", "video"]
    assert ("video", "Fal-Kling-V3-Pro") in calls
    assert notes and not any("GPU" in n for n in notes), notes
    assert any("等待生成" in n for n in notes)


def test_nodes_name_foundry_models_and_have_no_gpu_runner():
    for t in ("image.qwen", "video.h3"):
        assert NODES[t]["runner"].startswith("foundry:")
    assert "gpt-image-2.6-sunburst" in NODES["image.qwen"]["label"]
    assert "Fal-MiniMax-H3-Max" in NODES["video.h3"]["label"]
    assert "Fal-Kling-V3-Pro" in NODES["video.h3"]["label"]


def test_planner_estimates_say_foundry():
    assert "gpt-image-2.6-sunburst" in agent.COST["foundry:image"]
    assert "Foundry" in agent.COST["foundry:video"]
    assert not any("GPU" in agent.COST[k] for k in ("foundry:image", "foundry:video"))
    assert "GPU ~10 min" not in agent.EDIT_RULES and "Qwen" not in agent.EDIT_RULES
    wf = _wf()
    assert agent.gpu_cost(wf, ["i", "v"]) == 3


def test_foundry_nodes_run_one_at_a_time_per_module():
    assert engine._serial_key("foundry:image") == "foundry:image"
    assert engine._serial_key("gpu:music") == "music"
    assert engine._serial_key("cpu") is None
    assert "GPU" not in engine._queued_note("foundry:image")


def test_templates_still_validate():
    for t in store.templates():
        errs = validate(t)
        assert not errs, (t["id"], errs)
