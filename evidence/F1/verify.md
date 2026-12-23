# F1 verify
Re-run: `.venv/bin/python -m pytest -q -p no:warnings server/tests/foundry` (full verify list in commands.log).

Asserted (unit, mocked HTTP + credential): request body/URL/bearer for t2i; size mapping and crop to
1920x1080 / 1080x1920 / 1440x1440; rgba sends `background: transparent` and returns RGBA; 429 retried
after Retry-After, 60 s default, TimeoutError past `timeout`, `on_wait` called; API error message
surfaced; edit multipart to `/images/edits`; `status()` ready/unavailable shape.

Live (once per mode, keyless): t2i 16:9 -> 1920x1080 RGB; rgba 1:1 -> 1440x1440 RGBA, alpha min 0;
edit 1:1 -> 1440x1440. PNGs in this folder. Live outputs hit a 429 once (waited ~60 s) and recovered.

Not covered: `seed` is not sent; 9:16 only unit-tested (not live); edit takes new kwarg `images=`
(no existing caller passes reference images yet, wiring is for other issues).

Also changed: server/tests/test_mesh.py stubs `image.generate` instead of the GPU worker for the image module (the backend moved to Foundry); mesh assertions unchanged.
