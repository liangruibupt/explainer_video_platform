# G5 verify

Re-run: `.venv/bin/python -m pytest -q -p no:warnings server/tests/foundry server/tests/test_settings_api.py server/tests/test_validate.py server/tests/test_mesh.py server/tests/test_recover_startup.py server/tests/film`

Film build on beta (`EVP_FILM_HOME` set to the crew film home): `python -m app.film audio`, `render ch1`, `render ch2`, `overlay`, then the assemble step (ch5 render already present).

Asserted
- `ffprobe.txt`: film_2k.mp4 is 90.000 s, 2560x1440, 30 fps H.264 High, AAC 48 kHz stereo (G4 mix).
- `cut_check.json`: all 5 transition cuts are within 0.5 frame of G4's snapped times (limit 2 frames). This is computed from the assembly plan (frame-quantised), not measured from decoded video.
- `contact_sheet.png`: 18 frames every 5 s; `preview_480p.mp4` (2.2 MB).
- Unit tests: cut plan centring, cut drift detection, final command (2K, high profile, AAC 48 kHz, grade, grain, titles), ch6 screen blend and fade-out, overlay command.
- Final file path on beta: `$EVP_FILM_HOME/final/film_2k.mp4` (not committed).

Not covered
- AI clips for ch3, ch4, ch6 were NOT present on beta, so those chapters are titled colour cards (ch6 has the particle overlay screen-blended over a card). Re-run assemble once `clips/<shot>.mp4` exist; the code uses them automatically.
- Cut accuracy was not measured on decoded frames.
- Transitions are ffmpeg xfade effects (pixelize, zoomin, fade, dissolve, circleopen), not bespoke particle compositions.
- Ch5->ch6 transition type changed from crossfade to push_through (iris "eye" via circleopen) in timeline.json.
