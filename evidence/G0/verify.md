# G0 verify

Re-run: `.venv/bin/python -m pytest -q -p no:warnings server/tests/foundry server/tests/test_settings_api.py server/tests/test_validate.py server/tests/test_mesh.py server/tests/test_recover_startup.py server/tests/film`
(135 passed, see commands.log). Manual runs (with `EVP_FILM_HOME=/tmp/evp-film`, from `server/`):
`python -m app.film plan`, `python -m app.film assemble`, `python -m app.film render ch1`.

Asserted
- `plan` prints the timeline (plan.txt). Validation fails on gaps, overlaps, total != 90 s, unknown model/transition/kind (unit tests).
- `assemble` with all placeholder cards: ffprobe of the output (ffprobe_2k.txt) = h264, 2560x1440, 30 fps, 90.000 s.
- `render ch1`: Remotion `Ch1` rendered 1920x1080 to `renders/ch1.mp4` (ch1_render_frame.png). Node 18 system Node worked; no /opt/node22 on this crew VM.
- ffmpeg command construction (xfade offsets keep the total at 90 s, lanczos+unsharp 2K upscale) in tests/film.
- contact_sheet.png: one frame per chapter (from the card-only assemble).

Not covered
- assemble was run with colour cards only (ch1 render was made afterwards), so the render-input path is covered by command tests, not a run.
- Transitions use plain ffmpeg xfade stand-ins (pixelize/zoomin/fade/dissolve), not the real particle/push-through effects.
- Ch2/Ch5 render not run (same code path as Ch1). No audio. Code chapters render at 1080p, not 2K.
- assemble takes ~6 min on 2 vCPUs (2K encode); the 1080p master is not exported separately from the 2K in evidence.
