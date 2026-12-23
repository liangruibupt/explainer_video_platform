# G5 verify

Re-run: `.venv/bin/python -m pytest -q -p no:warnings server/tests/foundry server/tests/test_settings_api.py server/tests/test_validate.py server/tests/test_mesh.py server/tests/test_recover_startup.py server/tests/film`

Film build on beta (`EVP_FILM_HOME` set to the crew film home): `python -m app.film audio`, `render ch1`, `render ch2`, `overlay`, then the assemble step (ch5 render already present). AI clips: `python -m app.film ai` regenerated G1's six clips into `$EVP_FILM_HOME/ai/` (they were not cached on beta; one retry after a transient HTTP 408 on the status poll; ledger stays under the 90 s cap).

Asserted
- 161 passed (160 + the new test).
- `ffprobe.txt`: film_2k.mp4 is 90.000 s, 2560x1440, 30 fps H.264 High, AAC 48 kHz stereo (G4 mix).
- `cut_check.json`: all 5 transition cuts are within 0.5 frame of G4's snapped times (limit 2 frames). This is computed from the assembly plan (frame-quantised), not measured from decoded video.
- `contact_sheet.png`: 18 frames every 5 s, real AI footage in ch3 (lava Earth, primordial sea), ch4 (ancient city, modern city) and ch6 (AI shots under the particle overlay, closing on a wide shot, then the end card); `preview_480p.mp4` (4.6 MB).
- Unit tests: cut plan centring, cut drift detection, final command (2K, high profile, AAC 48 kHz, grade, grain, titles), ch6 screen blend and fade-out, overlay command.
- Final file path on beta: `$EVP_FILM_HOME/final/film_2k.mp4` (not committed).

Not covered
- New test: a clip at `ai/<shot>.mp4` is used instead of a colour card (path from `ai_shots.ai_dir`).
- Flaky test: `test_studio_wiring.py::test_video_post_with_model_reaches_generate` failed intermittently on 2 of 3 full runs (about 1 in 12 on this branch, 0 in 12 on master; too few to compare). Cause: the item JSON is written non-atomically (`app/media.py`) while the test polls it. Not touched here; worth its own issue.
- Cut accuracy was not measured on decoded frames.
- Transitions are ffmpeg xfade effects (pixelize, zoomin, fade, dissolve, circleopen), not bespoke particle compositions.
- Ch5->ch6 transition type changed from crossfade to push_through (iris "eye" via circleopen) in timeline.json.
