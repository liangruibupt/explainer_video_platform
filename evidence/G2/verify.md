# G2 verify: Ch1 Big Bang, Ch2 galaxies

Re-run the checks: `python3 -m venv .venv && .venv/bin/pip install -q -r server/requirements-dev.txt && .venv/bin/python -m pytest -q -p no:warnings server/tests/foundry server/tests/test_settings_api.py server/tests/test_validate.py server/tests/test_mesh.py server/tests/test_recover_startup.py server/tests/film`
(JS math tests alone: `cd server/app/film/js && node --test src/fieldmath.test.mjs`.)
Render: `cd server && python -m app.film render ch1` / `ch2` (output under `$EVP_FILM_HOME/renders/`).

## Result
- Verify commands: 136 passed (full log with exit codes in `commands.log`).
- `render ch1` and `ch2`: ffprobe on the real renders = 1920x1080, 30/1 fps, 450 frames (= 15.0 s; container duration field reads 15.06 s because of MP4 timestamp padding).
- Render time on 2 vCPUs (concurrency 2): **ch1 248 s, ch2 175 s**.
- Contact sheets (6 frames of the actual renders): `ch1_contact_sheet.png` (frames 12, 60, 150, 270, 360, 445), `ch2_contact_sheet.png` (same frames). 480p previews: `ch1_preview_480p.mp4` (0.9 MB), `ch2_preview_480p.mp4` (0.06 MB).
- `overlay_transparent_f360.png`: the reusable `ParticleOverlay` composition (`ParticleField` with `transparent`) as RGBA; checked corner pixel is (0,0,0,0), alpha range 0..255.

## Asserted
- Math helpers (JS, `fieldmath.test.mjs`, run from pytest `test_particle_math_js`): seeded RNG repeatability; log-spiral points satisfy r = a·exp(bθ), arms evenly spaced; rotation curve rises then flattens, angular velocity falls with radius; colour ramp white → blue → amber and clamping; Big Bang determinism, monotonic expansion, shock shell on the shock radius; galaxy collapse is deterministic and tighter than the initial cloud; transparent tonemap leaves empty pixels at alpha 0.
- Visual (contact sheets): Ch1 flash, expanding field, shock ring, white → blue → amber cooling, dolly-out with roll; Ch2 cloud collapsing into three spiral galaxies, rotating arms, orbiting camera ending close on one.

## Not covered
- Rendering uses a CPU software splatter on a 2D canvas (no WebGL / `@remotion/three`): the shared Remotion install has no three.js and headless CPU hosts have no GPU. Bloom is a blurred additive copy of the frame.
- Star-birth sparks and the spiral arm winding were judged by eye on 6 frames each, not by a frame-by-frame review of the video.
- Not tested: pixel-exact equality of two full renders (determinism is asserted on the math, not on encoded video).
- The JS test needs node; pytest fails (it does not skip) if node is missing.
- Ch1 to Ch2 `particle_dissolve` transition is G5's.

## Preview check (review round 2)
- Previews are force-added (`.gitignore` excludes `*.mp4`): `git add -f evidence/G2/ch*_preview_480p.mp4`.
- ffprobe: both 854x480, 450 frames, 15.000 s; ch1 0.87 MB, ch2 0.06 MB (both < 5 MB).
- ch2 is small because it is dark with few moving points, not empty: frames 30/150/300/440 show faint cloud, three collapsing cores, one spiral galaxy, close-up spiral arms.
- Re-run on head 90c8a48: one full run had 1 failure (`test_video_post_with_model_reaches_generate[Fal-MiniMax-H3-Max]`, JSONDecodeError, right after fresh venv install, not reproduced); the file passes alone and the full command passed 2 more times (136 passed). Possible flake, cause not found; see commands.log.
