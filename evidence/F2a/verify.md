# F2a verify

Re-run: `python3 -m venv .venv && .venv/bin/pip install -q -r server/requirements-dev.txt && .venv/bin/python -m pytest -q -p no:warnings server/tests/foundry server/tests/test_settings_api.py server/tests/test_validate.py server/tests/test_mesh.py server/tests/test_recover_startup.py`
Result: 83 passed, exit 0 (see commands.log).

## Settled live
- Base path: the **`/providers/falai/v1/<route>`** form works. The client uses the `status_url` / `response_url` returned by the submit call, falling back to `<base>/requests/<id>[/status]`.
- `video.url` is on the Foundry host and the download needs the bearer token (client sends it).
- Data URLs are accepted: image-to-video with a PNG data URL `image_url` worked.
- MiniMax 480P returns 832x480, 24 fps, H.264 + AAC, 5.17 s for `duration=5`.

## Asserted
Unit tests (mocked HTTP and credential): request path and body for t2v and i2v, `short_edge` to `resolution`, duration clamp 0.92-15, `prompt_expansion_mode: disabled`, `on_wait` called while polling, `timeout` raises `TimeoutError`, FAILED/error responses raise with fal's message, HTTP errors, unknown model `ValueError` listing supported, `EVP_VIDEO_MODEL`, `status()` shape for ready/unavailable.
Live: one t2v and one i2v call, ffprobe (`ffprobe.txt`) and frame grabs (`t2v_frame.jpg`, `i2v_frame.jpg`). MP4s not committed.

## Not covered
Kling (F2b); `seed` is not sent (not in MiniMax's schema); `aspect` is ignored for MiniMax; token refresh relies on the credential's own caching; no retry on 429/5xx.
