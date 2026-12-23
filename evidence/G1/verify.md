# G1 verify

Re-run checks: `cd <repo> && python3 -m venv .venv && .venv/bin/pip install -q -r server/requirements-dev.txt && .venv/bin/python -m pytest -q -p no:warnings server/tests/foundry server/tests/test_settings_api.py server/tests/test_validate.py server/tests/test_mesh.py server/tests/test_recover_startup.py server/tests/film`
(155 passed on the rebased head, which also includes master's G4 tests; both `ai --dry-run` and `audio --help` parse, see `commands.log`). Live run: `cd server && python -m app.film ai` (dry run: `--dry-run`).

## Live result (one real run, no retries)
Ledger total: **45 s of 90 s cap** (`ledger.json`, six entries, no retries).

| shot | model | duration | raw clip | normalised |
|---|---|---|---|---|
| ch3-s1 | Fal-Kling-V3-Pro | 8 s | 8.04 s | 8.00 s |
| ch3-s2 | Fal-MiniMax-H3-Max | 7 s | 7.29 s | 7.00 s (trimmed) |
| ch4-s1 | Fal-Kling-V3-Pro | 8 s | 8.04 s | 8.00 s |
| ch4-s2 | Fal-MiniMax-H3-Max | 7 s | 7.29 s | 7.00 s (trimmed) |
| ch6-s1 | Fal-Kling-V3-Pro | 8 s | 8.04 s | 8.00 s |
| ch6-s2 | Fal-MiniMax-H3-Max | 7 s | 7.29 s | 7.00 s (trimmed) |

All six: 1920x1080, 30 fps, h264 + aac audio (`ffprobe-<shot>.json`). Keyframes `keyframe-<shot>.jpg`, frame grabs `frame-<shot>.jpg` (downscaled to 960 px wide JPEG).
Note: the live MiniMax clips came back ~7.3 s, not ~0.7 s as the issue says; trim still applies.
Raw model clips carried an audio stream already; the normaliser adds silence only if absent.

## Asserted by tests (mocked image/video, real ffmpeg)
cap enforcement (refuses, no call made), failed call still charged, cache hit (no second call/charge), hash sensitivity, trim to exact duration with audio, normalisation 1920x1080/30fps/audio, dry-run, unknown shot, both models present, no placeholder prompts.

## Not covered
- Visual quality was only checked via frame grabs, not reviewed by a human.
- Clips are not yet wired into assemble (separate issue).
- Takes ~40 min live (keyframe 1/min limit plus slow video jobs), beyond the 15-min sizing.
- `commands-first-run-flaky.log`: the first verify run had 1 failure (`test_studio_wiring::test_video_post_with_model_reaches_generate[Fal-Kling-V3-Pro]`, JSON decode in a polling helper). It passed on three reruns (including the logged one) and on master; passes in isolation. Cause not identified; looks like a timing flake unrelated to this change (no foundry code touched).
