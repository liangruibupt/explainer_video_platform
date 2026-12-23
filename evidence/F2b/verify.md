# F2b verify: Fal-Kling-V3-Pro

Re-run: `.venv/bin/python -m pytest -q -p no:warnings server/tests/foundry` (full verify commands in `commands.log`).

## Asserted (unit, mocked HTTP)
- Routes `kling/v3/pro/text-to-video` and `.../image-to-video`; body has `model`, `prompt`.
- `duration` rounded half-up to an integer, clamped 3..15.
- `aspect` -> `aspect_ratio` (t2v); 16:9/9:16/1:1 pass through, others map to the nearest.
- i2v: `start_image_url` = PNG data URL; no `aspect_ratio` sent.
- `EVP_VIDEO_MODEL=Fal-Kling-V3-Pro` selects it by default.

## Live findings (one call each)
- t2v, 5 s: OK. `ffprobe.txt`: h264 1920x1080, **has an aac audio stream**, 5.04 s. Frame: `frame.jpg`.
- **`duration` must be sent as a string** (`"5"`); the live API rejects the JSON integer 5 (enum '3'..'15'). Client sends the integer-rounded value as a string.
- i2v, 3 s, start frame taken from the t2v clip: OK with **`start_image_url`** as a `data:image/png;base64,...` URL (data URLs accepted). `ffprobe_i2v.txt` has the output.

## Not covered
- `image_url` as an alternative field name was not tried.
- Whether i2v honours `aspect_ratio`: not sent; output follows the start image.
- `short_edge` and `seed` are ignored for Kling (not in the schema).
