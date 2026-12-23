# G3 verify: Chapter 5, digital network and AI awakening

Re-run the checks: `python3 -m venv .venv && .venv/bin/pip install -q -r server/requirements-dev.txt && .venv/bin/python -m pytest -q -p no:warnings server/tests/foundry server/tests/test_settings_api.py server/tests/test_validate.py server/tests/test_mesh.py server/tests/test_recover_startup.py server/tests/film`
(JS math alone: `cd server/app/film/js && node --test src/netmath.test.mjs`.) Render: `cd server && python -m app.film render ch5`.

## Result
- Verify commands: 145 passed, exit 0 (`commands.log`).
- `render ch5`: ffprobe = 1920x1080, 30/1 fps, 450 frames, duration 15.000000 s.
- **Render time: 146 s** on 2 vCPUs (concurrency 2).
- `ch5_contact_sheet.png`: frames 60, 150, 270, 345, 385, 440 (growth, flow + layered waves, sync onset, iris, push-through to light). `ch5_preview_480p.mp4`: 0.8 MB.

## Asserted (netmath.test.mjs, run from pytest `test_ch5_math_js`)
- Preferential attachment: seeded, m edges per new node, no duplicate edges, degree sum = 2E, heavy-tailed hubs, old nodes gain more links.
- Force layout: deterministic, finite, linked nodes closer than random pairs.
- Kuramoto: order parameter bounds, K=6 locks (r>0.95), K=0 stays incoherent (r<0.3), two-oscillator step attracts.
- Frame-by-frame sync simulation: deterministic, incoherent while growing, r>0.9 by 12.5 s.
- Node birth order, iris targets within pupil/limbus radii, awakening progress gating, camera pushes in then through at straight yaw.

## Not covered
- Look judged by eye on 6 frames; no frame-by-frame review. Determinism asserted on the math, not on encoded video.
- Rendering uses the shared CPU software splatter (no WebGL); Ch1/Ch2 untouched.
- The iris is built from radial fibre points; it reads as an eye but is stylised. The tunnel/flash end hands off to chapter 6, whose transition is G5's.
- Remotion base install was created locally for this run (not committed).
