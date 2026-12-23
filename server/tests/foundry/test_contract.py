"""Interface guard for the Foundry refactor (docs/FOUNDRY_MEDIA.md section 3).

image.generate / video.generate / status() are called from images.py, media.py, pipeline.py,
mesh_api.py and workflows/nodes.py. The backend may change; these call shapes may not.
"""
import inspect

from app import image, video


def _params(fn):
    return inspect.signature(fn).parameters


def test_image_generate_keeps_its_call_shape():
    p = _params(image.generate)
    for name in ("prompt", "ratio", "mode", "seed", "steps", "n", "timeout", "on_wait"):
        assert name in p, name


def test_video_generate_keeps_its_call_shape():
    p = _params(video.generate)
    for name in ("prompt", "aspect", "short_edge", "duration", "seed", "first_frame", "timeout",
                 "on_wait"):
        assert name in p, name


def test_status_functions_exist():
    assert callable(image.status) and callable(video.status)
