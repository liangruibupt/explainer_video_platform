# F3 verify

Re-run: `.venv/bin/python -m pytest -q -p no:warnings server/tests/foundry server/tests/test_settings_api.py server/tests/test_validate.py server/tests/test_mesh.py server/tests/test_recover_startup.py` and `cd web && npm ci && npm run build` (the build needs Node 20.19+ / 22; the crew VM's system Node 18 fails, so Node 22 was used).

Asserted (`server/tests/foundry/test_studio_wiring.py`, TestClient, `video.generate` mocked):
- `POST /api/videos` without `model` calls `video.generate(model=None)`; with either model it passes that model; an unknown model gives 422.
- `/api/image/status` and `/api/video/status` return `backend: "foundry"`, `deployed`, `state` `ready`/`unavailable` (+ `error`), `instances`, `desired`, `instance_type`.
- Workflow node `video.h3` has an optional `model` param (enum: empty, the two models); the validator rejects other values; the node passes `model` (empty becomes None) to `video.generate`.
- Browser run (real server on a test data dir, a placeholder resource name, headless Chromium): the video page shows "Foundry 已就绪", the select offers default/MiniMax/Kling, and the submit request body carries `"model":"Fal-Kling-V3-Pro"` (intercepted request). The image page also shows "Foundry 已就绪". Screenshots: `video-page.png`, `image-page.png`.

Not covered: no live Foundry call (none needed here). The headless box has no CJK fonts, so Chinese labels render as boxes in the screenshots (a font issue, not an app one). `pipeline.py` passes `job.get("video_model")`, but nothing sets that key yet: the explainer job has no UI for it, so the default is unchanged. The `video.h3` node still declares `runner="gpu:video"`; retiring that belongs to F4.
